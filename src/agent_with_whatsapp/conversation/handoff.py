"""Traspaso bot -> humano.

Un chat queda "en manos de un humano" (el bot no responde) cuando:
- el agente lo pide (Reply.handoff), o
- alguien responde desde Chatwoot o desde el teléfono (mensaje propio que no envió el bot).

Se libera al resolver la conversación en Chatwoot, por la API, o al expirar HANDOFF_TTL_HOURS.
"""

import hashlib

from redis.asyncio import Redis

_BOT_MARK_TTL = 120  # segundos para reconocer como propio un mensaje recién enviado por el bot


class Handoff:
    def __init__(self, redis: Redis, ttl_seconds: int) -> None:
        self.redis = redis
        self.ttl = ttl_seconds

    @staticmethod
    def _key(instance: str, chat_id: str) -> str:
        return f"wa:handoff:{instance}:{chat_id}"

    async def is_active(self, instance: str, chat_id: str) -> bool:
        return bool(await self.redis.exists(self._key(instance, chat_id)))

    async def activate(self, instance: str, chat_id: str, reason: str) -> None:
        await self.redis.set(self._key(instance, chat_id), reason or "humano", ex=self.ttl)

    async def release(self, instance: str, chat_id: str) -> bool:
        return bool(await self.redis.delete(self._key(instance, chat_id)))

    async def release_chat(self, chat_id: str) -> int:
        """Libera el chat en todas las instancias."""
        n = 0
        async for key in self.redis.scan_iter(match=f"wa:handoff:*:{chat_id}"):
            n += await self.redis.delete(key)
        return n

    async def list_active(self) -> list[dict[str, str | int]]:
        out = []
        async for key in self.redis.scan_iter(match="wa:handoff:*"):
            _, _, instance, chat_id = str(key).split(":", 3)
            out.append({
                "instance": instance,
                "chat_id": chat_id,
                "reason": await self.redis.get(key) or "",
                "ttl_seconds": await self.redis.ttl(key),
            })
        return out

    # --- Distinguir mensajes del bot de los de un humano ---
    @staticmethod
    def _text_key(instance: str, chat_id: str, text: str) -> str:
        digest = hashlib.sha256(text.strip().encode()).hexdigest()[:24]
        return f"wa:bottext:{instance}:{chat_id}:{digest}"

    async def expect_bot_message(self, instance: str, chat_id: str, text: str) -> None:
        """Llamar ANTES de enviar: el webhook del envío puede llegar antes que la respuesta HTTP."""
        await self.redis.set(self._text_key(instance, chat_id, text), 1, ex=_BOT_MARK_TTL)

    async def mark_bot_message(self, instance: str, message_id: str) -> None:
        await self.redis.set(f"wa:botmsg:{instance}:{message_id}", 1, ex=86400)

    async def is_bot_message(self, instance: str, chat_id: str, message_id: str, text: str | None) -> bool:
        if await self.redis.exists(f"wa:botmsg:{instance}:{message_id}"):
            return True
        return bool(text) and bool(await self.redis.exists(self._text_key(instance, chat_id, text or "")))
