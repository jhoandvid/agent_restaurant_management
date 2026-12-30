from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

from ..evolution.schemas import IncomingMessage
from ..shop import Customer, CustomerData, Order, OrderDesk
from ..shop.session import WEB as WEB  # Turn.instance del chat de la página

Role = Literal["user", "assistant", "human"]
CaseKind = Literal["cancelacion", "cambio", "reclamo", "humano"]


@dataclass(frozen=True)
class HistoryItem:
    """Mensaje previo del chat. `human` = respuesta de un asesor (Chatwoot o el teléfono)."""

    role: Role
    content: str
    created_at: datetime | None = None
    message_id: str | None = None  # id de WhatsApp, para volver a abrir un adjunto


@dataclass
class Turn:
    """Lo que recibe el agente: los mensajes nuevos (ya agrupados) + el historial."""

    instance: str
    chat_id: str  # remoteJid; úsalo como id de conversación
    number: str
    contact_name: str | None
    messages: list[IncomingMessage]
    history: list[HistoryItem] = field(default_factory=list)
    customer: Customer | None = None  # lo que ya se sabe del cliente
    orders: list[Order] = field(default_factory=list)  # sus últimos pedidos, del más reciente al más antiguo
    desk: OrderDesk | None = None  # carta, carrito, datos y pedidos: todo lo que puede hacer el cliente

    @property
    def text(self) -> str:
        """Mensajes nuevos unidos en un solo texto. Los adjuntos se ven como [imageMessage], etc."""
        return "\n".join(render_message(m) for m in self.messages)


@dataclass
class Reply:
    """Respuesta del agente. Ambos campos son opcionales."""

    text: str | None = None
    # True = pasar la conversación a un humano (el bot queda en silencio en este chat)
    handoff: bool = False
    handoff_reason: str | None = None
    # Con handoff: de qué trata el caso que verá el equipo en /panel/conversaciones (por defecto, "humano")
    case_kind: CaseKind | None = None
    order_number: int | None = None
    # Datos del cliente que el agente entendió en la conversación: se guardan en su ficha
    customer: CustomerData | None = None


@runtime_checkable
class Agent(Protocol):
    async def reply(self, turn: Turn) -> Reply | None: ...


def render_message(msg: IncomingMessage) -> str:
    if msg.text:
        return msg.text
    return f"[{msg.message_type}]"
