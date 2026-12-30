"""Pausa del bot cuando un cliente lo satura: demasiados mensajes seguidos o insistir en temas ajenos al restaurante.

No se bloquea al cliente ni se le avisa por WhatsApp: el bot deja de leerlo y responderle, y el chat aparece como
"Saturando" en /panel/conversaciones para que lo atienda el equipo. Cada reincidencia alarga la pausa (5, 10, 15… min).
El nivel se olvida tras 24 h sin pausas nuevas o cuando el equipo devuelve el chat al bot.
"""

import time
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel
from redis.asyncio import Redis

Reason = Literal["flood", "off_topic"]

_MEMORY = 86400  # segundos que se recuerda el nivel
_OFF_TOPIC_WINDOW = 3600
_MAX_MINUTES = 60


class Pause(BaseModel):
    level: int  # cuántas veces ha saturado
    reason: Reason
    until: datetime

    @property
    def active(self) -> bool:
        return self.until > datetime.now(UTC)


class SpamGuard:
    def __init__(self, redis: Redis, max_messages: int, window_seconds: int, max_off_topic: int, minutes: int) -> None:
        """Un máximo en 0 desactiva ese control."""
        self.redis = redis
        self.max_messages = max_messages
        self.window = window_seconds
        self.max_off_topic = max_off_topic
        self.minutes = minutes

    @staticmethod
    def _key(instance: str, chat_id: str) -> str:
        return f"wa:spam:{instance}:{chat_id}"

    async def message(self, instance: str, chat_id: str) -> None:
        """Llamar con cada mensaje, también durante la pausa: si sigue insistiendo, se alarga."""
        if self.max_messages:
            await self._count("flood", instance, chat_id, self.max_messages + 1, self.window)

    async def off_topic(self, instance: str, chat_id: str) -> None:
        if self.max_off_topic:
            await self._count("off_topic", instance, chat_id, self.max_off_topic, _OFF_TOPIC_WINDOW)

    async def _count(self, reason: Reason, instance: str, chat_id: str, limit: int, window: int) -> None:
        counter = f"wa:spamcount:{reason}:{instance}:{chat_id}"
        async with self.redis.pipeline(transaction=True) as p:
            _, used = await p.set(counter, 0, ex=window, nx=True).incr(counter).execute()
        if used != limit:  # igualdad: dos mensajes a la vez no cuentan como dos pausas
            return
        await self.redis.delete(counter)
        key = self._key(instance, chat_id)
        level = await self.redis.hincrby(key, "level", 1)
        until = time.time() + min(self.minutes * level, _MAX_MINUTES) * 60
        async with self.redis.pipeline(transaction=True) as p:
            await p.hset(key, mapping={"reason": reason, "until": until}).expire(key, _MEMORY).execute()

    async def get(self, instance: str, chat_id: str) -> Pause | None:
        """La última pausa de este chat, aunque ya haya terminado."""
        data = await self.redis.hgetall(self._key(instance, chat_id))
        return Pause.model_validate(data) if "until" in data else None

    async def paused(self, instance: str, chat_id: str) -> bool:
        pause = await self.get(instance, chat_id)
        return pause is not None and pause.active

    async def all(self) -> dict[tuple[str, str], Pause]:
        found = {}
        async for key in self.redis.scan_iter(match="wa:spam:*"):
            _, _, instance, chat_id = str(key).split(":", 3)
            if pause := await self.get(instance, chat_id):
                found[(instance, chat_id)] = pause
        return found

    async def clear(self, instance: str, chat_id: str) -> bool:
        """Vuelve a empezar de cero. True si el bot estaba en pausa."""
        paused = await self.paused(instance, chat_id)
        await self.redis.delete(
            self._key(instance, chat_id),
            *(f"wa:spamcount:{reason}:{instance}:{chat_id}" for reason in ("flood", "off_topic")),
        )
        return paused

    async def clear_chat(self, chat_id: str) -> None:
        """En todas las instancias (Chatwoot no la conoce)."""
        for instance, chat in await self.all():
            if chat == chat_id:
                await self.clear(instance, chat)
