"""Casos: conversaciones que necesitan a una persona (cancelación, cambio, reclamo o hablar con alguien).

El bot calla mientras el caso siga abierto, salvo que nadie del equipo responda a tiempo (ver resume.py). Un traspaso sin caso (alguien del equipo respondió por su
cuenta) sigue venciendo con HANDOFF_TTL_HOURS.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal, get_args

from pydantic import BaseModel

from ..agents.base import CaseKind, HistoryItem, Role
from ..shop import BotSettings

if TYPE_CHECKING:
    from ..handlers import Context

# attention = rojo; in_progress = el equipo ya contestó; taken = lo lleva el equipo sin caso; normal = lo atiende el bot
# saturated = el bot está en pausa porque el cliente lo satura (ver spam.py)
State = Literal["attention", "in_progress", "taken", "saturated", "normal"]
KINDS = get_args(CaseKind)


class Case(BaseModel):
    kind: CaseKind
    reason: str
    order_number: int | None
    created_at: datetime


# Si lo último fue una despedida no hay nada que contestar
_CLOSING = {
    "gracias", "muchas", "mil", "ok", "okay", "vale", "listo", "dale", "bueno", "perfecto", "genial", "super", "entendido",
    "de", "acuerdo", "muy", "amable", "chao", "adios", "feliz", "dia", "tarde", "noche", "buen", "buena",
}


def is_closing(text: str) -> bool:
    if re.fullmatch(r"\[\w+\]", text):  # un adjunto
        return False
    plain = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))
    return "?" not in text and set(re.findall(r"[a-z0-9]+", plain)) <= _CLOSING


@dataclass
class Chat:
    """Resumen de una conversación."""

    instance: str
    chat_id: str
    phone: str = ""
    name: str = ""
    last_role: Role | None = None
    last_text: str = ""
    last_at: datetime | None = None
    user_at: datetime | None = None  # último mensaje del cliente
    human_at: datetime | None = None  # última respuesta del equipo
    case: Case | None = None

    @property
    def waiting_since(self) -> datetime | None:
        """Desde cuándo espera una respuesta del equipo; None si no espera."""
        if self.case is None:
            return None
        if self.human_at is None or self.human_at < self.case.created_at:
            return self.case.created_at
        return self.user_at if self.user_at and self.user_at > self.human_at else None

    def state(self, silent: bool, paused: bool = False) -> State:
        if self.case:
            return "attention" if self.waiting_since else "in_progress"
        if silent:
            return "taken"
        return "saturated" if paused else "normal"


async def is_attended(ctx: "Context", instance: str, chat_id: str) -> bool:
    """El bot no responde: está apagado, lo atiende una persona o está en pausa por saturación."""
    return not (await ctx.shop.bot_settings()).enabled or await _with_team(ctx, instance, chat_id) or await ctx.spam.paused(instance, chat_id)


async def _with_team(ctx: "Context", instance: str, chat_id: str) -> bool:
    if await ctx.handoff.is_active(instance, chat_id):
        return True
    return await ctx.store.case(instance, chat_id) is not None and not await ctx.handoff.resumed(instance, chat_id)


async def count_message(ctx: "Context", instance: str, chat_id: str) -> None:
    """Cuenta para la pausa por saturación. Si el bot no contesta no gasta nada, así que no cuenta."""
    if (await ctx.shop.bot_settings()).enabled and not await _with_team(ctx, instance, chat_id):
        await ctx.spam.message(instance, chat_id)


HANDLED = "wa:handled"  # con el bot apagado: hasta cuándo el equipo dio por atendido cada chat


async def set_bot(ctx: "Context", enabled: bool) -> BotSettings:
    old = await ctx.shop.bot_settings()
    if old.enabled == enabled:
        return old
    settings = BotSettings(enabled=enabled, off_since=None if enabled else datetime.now(UTC))
    await ctx.redis.delete(HANDLED)
    await ctx.shop.save_bot_settings(settings)
    return settings


async def manual_waiting(ctx: "Context", chats: list[Chat]) -> dict[tuple[str, str], datetime]:
    """Con el bot apagado, quiénes escribieron y nadie les ha contestado (y desde cuándo). Encendido, nadie."""
    bot = await ctx.shop.bot_settings()
    if bot.enabled or bot.off_since is None:
        return {}
    handled = await ctx.redis.hgetall(HANDLED)
    waiting = {}
    for c in chats:
        since = bot.off_since
        if done := handled.get(f"{c.instance}|{c.chat_id}"):
            since = max(since, datetime.fromisoformat(done))
        if c.last_role == "user" and c.user_at and c.user_at > since and not is_closing(c.last_text):
            waiting[c.instance, c.chat_id] = c.user_at
    return waiting


async def bot_history(ctx: "Context", instance: str, chat_id: str) -> list[HistoryItem]:
    """Lo que recuerda el agente. Lo escrito hasta el final de la última pausa no se lee; el carrito sí se conserva."""
    items = await ctx.store.history(instance, chat_id, ctx.settings.agent_history_limit)
    pause = await ctx.spam.get(instance, chat_id)
    return [i for i in items if i.created_at is None or i.created_at > pause.until] if pause else items


async def open_case(
    ctx: "Context", instance: str, chat_id: str, kind: str | None, reason: str, order_number: int | None = None
) -> None:
    known: CaseKind = kind if kind in KINDS else "humano"  # type: ignore[assignment]
    await ctx.store.open_case(instance, chat_id, known, reason[:500], order_number)
    await ctx.handoff.activate(instance, chat_id, reason)


async def release(ctx: "Context", instance: str, chat_id: str) -> bool:
    """Cierra el caso, si hay, y el bot vuelve a atender."""
    if not (await ctx.shop.bot_settings()).enabled:
        await ctx.redis.hset(HANDLED, f"{instance}|{chat_id}", datetime.now(UTC).isoformat())
    resolved = await ctx.store.resolve_case(chat_id, instance)
    unpaused = await ctx.spam.clear(instance, chat_id)
    return await ctx.handoff.release(instance, chat_id) or resolved or unpaused
