"""Historial de conversaciones (memoria del agente)."""

from collections import defaultdict
from datetime import UTC, datetime
from typing import Protocol

import asyncio

import asyncpg

from ..agents.base import HistoryItem, Role

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id            BIGSERIAL PRIMARY KEY,
    instance      TEXT        NOT NULL,
    chat_id       TEXT        NOT NULL,
    role          TEXT        NOT NULL CHECK (role IN ('user', 'assistant', 'human')),
    content       TEXT        NOT NULL,
    wa_message_id TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS messages_chat_idx ON messages (instance, chat_id, id DESC);
"""


class Store(Protocol):
    async def add(self, instance: str, chat_id: str, role: Role, content: str, wa_message_id: str | None = None) -> None: ...
    async def history(self, instance: str, chat_id: str, limit: int) -> list[HistoryItem]: ...
    async def clear(self, instance: str, chat_id: str) -> None: ...
    async def close(self) -> None: ...


class PostgresStore:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    @classmethod
    async def connect(cls, dsn: str, retries: int = 30) -> "PostgresStore":
        for attempt in range(retries):
            try:
                pool = await asyncpg.create_pool(dsn, min_size=1, max_size=10)
                break
            except (OSError, asyncpg.PostgresError):  # Postgres aún arrancando o reiniciando
                if attempt == retries - 1:
                    raise
                await asyncio.sleep(2)
        async with pool.acquire() as conn:
            await conn.execute(SCHEMA)
        return cls(pool)

    async def add(self, instance: str, chat_id: str, role: Role, content: str, wa_message_id: str | None = None) -> None:
        await self.pool.execute(
            "INSERT INTO messages (instance, chat_id, role, content, wa_message_id) VALUES ($1, $2, $3, $4, $5)",
            instance, chat_id, role, content, wa_message_id,
        )

    async def history(self, instance: str, chat_id: str, limit: int) -> list[HistoryItem]:
        rows = await self.pool.fetch(
            "SELECT role, content, created_at FROM messages WHERE instance = $1 AND chat_id = $2 "
            "ORDER BY id DESC LIMIT $3",
            instance, chat_id, limit,
        )
        return [HistoryItem(r["role"], r["content"], r["created_at"]) for r in reversed(rows)]

    async def clear(self, instance: str, chat_id: str) -> None:
        await self.pool.execute("DELETE FROM messages WHERE instance = $1 AND chat_id = $2", instance, chat_id)

    async def close(self) -> None:
        await self.pool.close()


class MemoryStore:
    """Para pruebas o si no hay DATABASE_URL (se pierde al reiniciar)."""

    def __init__(self) -> None:
        self._data: dict[tuple[str, str], list[HistoryItem]] = defaultdict(list)

    async def add(self, instance: str, chat_id: str, role: Role, content: str, wa_message_id: str | None = None) -> None:
        self._data[(instance, chat_id)].append(HistoryItem(role, content, datetime.now(UTC)))

    async def history(self, instance: str, chat_id: str, limit: int) -> list[HistoryItem]:
        return self._data[(instance, chat_id)][-limit:]

    async def clear(self, instance: str, chat_id: str) -> None:
        self._data.pop((instance, chat_id), None)

    async def close(self) -> None:
        pass
