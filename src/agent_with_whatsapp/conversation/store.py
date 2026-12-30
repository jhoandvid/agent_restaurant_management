"""Historial de conversaciones (memoria del agente)."""

from collections import defaultdict
from datetime import UTC, datetime
from typing import Protocol

import asyncio

import asyncpg

from ..agents.base import CaseKind, HistoryItem, Role
from .cases import Case, Chat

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
CREATE TABLE IF NOT EXISTS chats (
    instance TEXT NOT NULL,
    chat_id  TEXT NOT NULL,
    phone    TEXT NOT NULL DEFAULT '',
    name     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (instance, chat_id)
);
CREATE TABLE IF NOT EXISTS cases (
    id           BIGSERIAL PRIMARY KEY,
    instance     TEXT        NOT NULL,
    chat_id      TEXT        NOT NULL,
    kind         TEXT        NOT NULL CHECK (kind IN ('cancelacion', 'cambio', 'reclamo', 'humano')),
    reason       TEXT        NOT NULL DEFAULT '',
    order_number BIGINT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at  TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS cases_open_idx ON cases (instance, chat_id) WHERE resolved_at IS NULL;
"""

# $1: solo con caso abierto. $2 y $3: una sola conversación, o NULL
CHATS = """
WITH m AS (
    SELECT instance, chat_id, max(id) AS last_id, max(created_at) FILTER (WHERE role = 'user') AS user_at,
        max(created_at) FILTER (WHERE role = 'human') AS human_at
    FROM messages
    WHERE (NOT $1 OR (instance, chat_id) IN (SELECT instance, chat_id FROM cases WHERE resolved_at IS NULL))
        AND ($2::text IS NULL OR (instance = $2 AND chat_id = $3))
    GROUP BY instance, chat_id
), k AS (
    SELECT instance, chat_id FROM m UNION
    SELECT instance, chat_id FROM cases
    WHERE resolved_at IS NULL AND ($2::text IS NULL OR (instance = $2 AND chat_id = $3))
)
SELECT k.instance, k.chat_id, coalesce(t.phone, '') AS phone, coalesce(t.name, '') AS name,
    l.role AS last_role, coalesce(left(l.content, 200), '') AS last_text, l.created_at AS last_at, m.user_at, m.human_at,
    c.kind, c.reason, c.order_number, c.created_at AS case_at
FROM k LEFT JOIN m USING (instance, chat_id) LEFT JOIN chats t USING (instance, chat_id)
LEFT JOIN messages l ON l.id = m.last_id
LEFT JOIN cases c ON c.instance = k.instance AND c.chat_id = k.chat_id AND c.resolved_at IS NULL
"""


class Store(Protocol):
    async def add(self, instance: str, chat_id: str, role: Role, content: str, wa_message_id: str | None = None) -> None: ...
    async def history(self, instance: str, chat_id: str, limit: int) -> list[HistoryItem]: ...
    async def clear(self, instance: str, chat_id: str) -> None: ...
    async def set_contact(self, instance: str, chat_id: str, phone: str, name: str) -> None: ...
    async def chats(self, only_open: bool = False) -> list[Chat]: ...
    async def chat(self, instance: str, chat_id: str) -> Chat | None: ...
    async def case(self, instance: str, chat_id: str) -> Case | None: ...
    async def open_case(
        self, instance: str, chat_id: str, kind: CaseKind, reason: str, order_number: int | None
    ) -> None: ...
    async def resolve_case(self, chat_id: str, instance: str | None = None) -> bool: ...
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
            "SELECT role, content, created_at, wa_message_id FROM messages WHERE instance = $1 AND chat_id = $2 "
            "ORDER BY id DESC LIMIT $3",
            instance, chat_id, limit,
        )
        return [HistoryItem(r["role"], r["content"], r["created_at"], r["wa_message_id"]) for r in reversed(rows)]

    async def clear(self, instance: str, chat_id: str) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute("DELETE FROM messages WHERE instance = $1 AND chat_id = $2", instance, chat_id)
            await conn.execute("DELETE FROM chats WHERE instance = $1 AND chat_id = $2", instance, chat_id)

    async def set_contact(self, instance: str, chat_id: str, phone: str, name: str) -> None:
        """Lo vacío no borra lo que ya se sabía."""
        await self.pool.execute(
            "INSERT INTO chats AS c (instance, chat_id, phone, name) VALUES ($1, $2, $3, $4) "
            "ON CONFLICT (instance, chat_id) DO UPDATE SET phone = coalesce(nullif(excluded.phone, ''), c.phone), "
            "name = coalesce(nullif(excluded.name, ''), c.name)",
            instance, chat_id, phone, name,
        )

    @staticmethod
    def _chat(row: asyncpg.Record) -> Chat:
        data = dict(row)
        case = {"kind": data.pop("kind"), "reason": data.pop("reason"), "order_number": data.pop("order_number"),
                "created_at": data.pop("case_at")}
        return Chat(**data, case=Case(**case) if case["kind"] else None)

    async def chats(self, only_open: bool = False) -> list[Chat]:
        return [self._chat(r) for r in await self.pool.fetch(CHATS, only_open, None, None)]

    async def chat(self, instance: str, chat_id: str) -> Chat | None:
        row = await self.pool.fetchrow(CHATS, False, instance, chat_id)
        return self._chat(row) if row else None

    async def case(self, instance: str, chat_id: str) -> Case | None:
        row = await self.pool.fetchrow(
            "SELECT kind, reason, order_number, created_at FROM cases "
            "WHERE instance = $1 AND chat_id = $2 AND resolved_at IS NULL",
            instance, chat_id,
        )
        return Case(**row) if row else None

    async def open_case(
        self, instance: str, chat_id: str, kind: CaseKind, reason: str, order_number: int | None
    ) -> None:
        """Uno por conversación: si ya hay, se queda con el motivo nuevo y su fecha original."""
        await self.pool.execute(
            "INSERT INTO cases (instance, chat_id, kind, reason, order_number) VALUES ($1, $2, $3, $4, $5) "
            "ON CONFLICT (instance, chat_id) WHERE resolved_at IS NULL DO UPDATE SET kind = excluded.kind, "
            "reason = excluded.reason, order_number = excluded.order_number",
            instance, chat_id, kind, reason, order_number,
        )

    async def resolve_case(self, chat_id: str, instance: str | None = None) -> bool:
        """Sin instancia, en todas (Chatwoot no la conoce)."""
        done = await self.pool.fetch(
            "UPDATE cases SET resolved_at = now() WHERE chat_id = $1 AND ($2::text IS NULL OR instance = $2) "
            "AND resolved_at IS NULL RETURNING id",
            chat_id, instance,
        )
        return bool(done)

    async def close(self) -> None:
        await self.pool.close()


class MemoryStore:
    """Para pruebas o si no hay DATABASE_URL (se pierde al reiniciar)."""

    def __init__(self) -> None:
        self._data: dict[tuple[str, str], list[HistoryItem]] = defaultdict(list)
        self._contacts: dict[tuple[str, str], tuple[str, str]] = {}
        self._cases: dict[tuple[str, str], Case] = {}

    async def add(self, instance: str, chat_id: str, role: Role, content: str, wa_message_id: str | None = None) -> None:
        self._data[(instance, chat_id)].append(HistoryItem(role, content, datetime.now(UTC), wa_message_id))

    async def history(self, instance: str, chat_id: str, limit: int) -> list[HistoryItem]:
        return self._data[(instance, chat_id)][-limit:]

    async def clear(self, instance: str, chat_id: str) -> None:
        self._data.pop((instance, chat_id), None)
        self._contacts.pop((instance, chat_id), None)

    async def set_contact(self, instance: str, chat_id: str, phone: str, name: str) -> None:
        old_phone, old_name = self._contacts.get((instance, chat_id), ("", ""))
        self._contacts[(instance, chat_id)] = (phone or old_phone, name or old_name)

    async def chats(self, only_open: bool = False) -> list[Chat]:
        keys = dict.fromkeys([*(k for k, items in self._data.items() if items), *self._cases])
        return [c for k in keys if (not only_open or k in self._cases) and (c := await self.chat(*k))]

    async def chat(self, instance: str, chat_id: str) -> Chat | None:
        key = (instance, chat_id)
        items, case = self._data.get(key, []), self._cases.get(key)
        if not items and case is None:
            return None
        phone, name = self._contacts.get(key, ("", ""))
        chat = Chat(instance, chat_id, phone, name, case=case)
        if items:
            chat.last_role, chat.last_text, chat.last_at = items[-1].role, items[-1].content[:200], items[-1].created_at
            chat.user_at = max((i.created_at for i in items if i.role == "user" and i.created_at), default=None)
            chat.human_at = max((i.created_at for i in items if i.role == "human" and i.created_at), default=None)
        return chat

    async def case(self, instance: str, chat_id: str) -> Case | None:
        return self._cases.get((instance, chat_id))

    async def open_case(
        self, instance: str, chat_id: str, kind: CaseKind, reason: str, order_number: int | None
    ) -> None:
        old = self._cases.get((instance, chat_id))
        self._cases[(instance, chat_id)] = Case(
            kind=kind, reason=reason, order_number=order_number, created_at=old.created_at if old else datetime.now(UTC)
        )

    async def resolve_case(self, chat_id: str, instance: str | None = None) -> bool:
        found = [k for k in self._cases if k[1] == chat_id and instance in (None, k[0])]
        for key in found:
            del self._cases[key]
        return bool(found)

    async def close(self) -> None:
        pass
