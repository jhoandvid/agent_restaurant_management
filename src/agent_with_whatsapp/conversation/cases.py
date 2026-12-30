"""Casos: conversaciones que necesitan a una persona (cancelación, cambio, reclamo o hablar con alguien).

El bot calla mientras el caso siga abierto, sin vencimiento. Un traspaso sin caso (alguien del equipo respondió por su
cuenta) sigue venciendo con HANDOFF_TTL_HOURS.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal, get_args

from pydantic import BaseModel

from ..agents.base import CaseKind, Role

if TYPE_CHECKING:
    from ..handlers import Context

# attention = rojo; in_progress = el equipo ya contestó; taken = lo lleva el equipo sin caso; normal = lo atiende el bot
State = Literal["attention", "in_progress", "taken", "normal"]
KINDS = get_args(CaseKind)


class Case(BaseModel):
    kind: CaseKind
    reason: str
    order_number: int | None
    created_at: datetime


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

    def state(self, silent: bool) -> State:
        if self.case:
            return "attention" if self.waiting_since else "in_progress"
        return "taken" if silent else "normal"


async def is_attended(ctx: "Context", instance: str, chat_id: str) -> bool:
    """Lo atiende una persona: el bot no responde."""
    return await ctx.handoff.is_active(instance, chat_id) or await ctx.store.case(instance, chat_id) is not None


async def open_case(
    ctx: "Context", instance: str, chat_id: str, kind: str | None, reason: str, order_number: int | None = None
) -> None:
    known: CaseKind = kind if kind in KINDS else "humano"  # type: ignore[assignment]
    await ctx.store.open_case(instance, chat_id, known, reason[:500], order_number)
    await ctx.handoff.activate(instance, chat_id, reason)


async def release(ctx: "Context", instance: str, chat_id: str) -> bool:
    """Cierra el caso, si hay, y el bot vuelve a atender."""
    resolved = await ctx.store.resolve_case(chat_id, instance)
    return await ctx.handoff.release(instance, chat_id) or resolved
