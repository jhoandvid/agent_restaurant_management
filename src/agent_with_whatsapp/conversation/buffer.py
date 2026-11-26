"""Cola de mensajes entrantes en Redis.

- Agrupa mensajes seguidos del mismo chat (debounce): se procesan juntos tras N segundos sin mensajes nuevos.
- Un candado por chat: nunca se procesan dos lotes del mismo chat a la vez.
- Durable: si la app se reinicia a mitad de proceso, el lote se vuelve a encolar al arrancar.
- Reintentos con espera creciente; tras AGENT_MAX_RETRIES el lote pasa a `wa:dead`.

Diseñado para UNA réplica de la app.
"""

import json
import logging
import time

from redis.asyncio import Redis

from ..evolution.schemas import IncomingMessage

log = logging.getLogger(__name__)

DUE = "wa:due"
DEAD = "wa:dead"
LOCK_TTL = 300

# Saca el chat de la cola SOLO si sigue vencido (un mensaje nuevo pudo aplazarlo) y mueve
# el buffer a "procesando" de forma atómica.
_CLAIM = """
local score = redis.call('ZSCORE', KEYS[1], ARGV[1])
if not score or tonumber(score) > tonumber(ARGV[2]) then return 0 end
redis.call('ZREM', KEYS[1], ARGV[1])
if redis.call('EXISTS', KEYS[2]) == 0 then return 0 end
redis.call('RENAME', KEYS[2], KEYS[3])
return 1
"""

# Devuelve el lote en proceso al inicio del buffer (conserva el orden) y lo reprograma.
_REQUEUE = """
local proc = redis.call('LRANGE', KEYS[2], 0, -1)
if #proc == 0 then return 0 end
for i = #proc, 1, -1 do redis.call('LPUSH', KEYS[1], proc[i]) end
redis.call('DEL', KEYS[2])
redis.call('ZADD', KEYS[3], ARGV[2], ARGV[1])
return #proc
"""


class MessageBuffer:
    def __init__(self, redis: Redis, debounce_seconds: float, max_retries: int = 3) -> None:
        self.redis = redis
        self.debounce = debounce_seconds
        self.max_retries = max_retries
        self._claim = redis.register_script(_CLAIM)
        self._requeue = redis.register_script(_REQUEUE)

    @staticmethod
    def chat_key(instance: str, chat_id: str) -> str:
        return f"{instance}|{chat_id}"

    @staticmethod
    def split_key(key: str) -> tuple[str, str]:
        instance, _, chat_id = key.partition("|")
        return instance, chat_id

    async def push(self, msg: IncomingMessage) -> None:
        key = self.chat_key(msg.instance, msg.remote_jid)
        payload = msg.model_dump_json(exclude={"raw"})
        async with self.redis.pipeline(transaction=True) as p:
            p.rpush(f"wa:buf:{key}", payload)
            p.zadd(DUE, {key: time.time() + self.debounce})
            await p.execute()

    async def claim_due(self) -> list[tuple[str, list[IncomingMessage]]]:
        now = time.time()
        claimed = []
        for raw_key in await self.redis.zrangebyscore(DUE, "-inf", now, start=0, num=100):
            key = raw_key.decode() if isinstance(raw_key, bytes) else raw_key
            if not await self.redis.set(f"wa:lock:{key}", 1, nx=True, ex=LOCK_TTL):
                continue  # ese chat se está procesando; se reintenta en la próxima vuelta
            ok = await self._claim(keys=[DUE, f"wa:buf:{key}", f"wa:proc:{key}"], args=[key, now])
            if not ok:
                await self.redis.delete(f"wa:lock:{key}")
                continue
            items = await self.redis.lrange(f"wa:proc:{key}", 0, -1)
            claimed.append((key, [IncomingMessage.model_validate_json(i) for i in items]))
        return claimed

    async def done(self, key: str) -> None:
        await self.redis.delete(f"wa:proc:{key}", f"wa:lock:{key}", f"wa:tries:{key}")

    async def fail(self, key: str, retryable: bool = True) -> bool:
        """Reencola el lote. Devuelve True si se descartó (sin más reintentos)."""
        tries = await self.redis.incr(f"wa:tries:{key}")
        await self.redis.expire(f"wa:tries:{key}", 3600)
        if not retryable or tries > self.max_retries:
            items = await self.redis.lrange(f"wa:proc:{key}", 0, -1)
            await self.redis.rpush(DEAD, json.dumps({"key": key, "items": [i if isinstance(i, str) else i.decode() for i in items], "at": time.time()}))
            log.error("Lote de %s descartado tras %s intentos (ver lista Redis %s)", key, tries, DEAD)
            await self.done(key)
            return True
        delay = min(5 * 2 ** (tries - 1), 120)
        await self._requeue(keys=[f"wa:buf:{key}", f"wa:proc:{key}", DUE], args=[key, time.time() + delay])
        await self.redis.delete(f"wa:lock:{key}")
        return False

    async def recover(self) -> int:
        """Al arrancar: reencola los lotes que quedaron a medias."""
        n = 0
        async for raw in self.redis.scan_iter(match="wa:proc:*"):
            key = (raw.decode() if isinstance(raw, bytes) else raw).removeprefix("wa:proc:")
            await self._requeue(keys=[f"wa:buf:{key}", f"wa:proc:{key}", DUE], args=[key, time.time()])
            await self.redis.delete(f"wa:lock:{key}")
            n += 1
        return n
