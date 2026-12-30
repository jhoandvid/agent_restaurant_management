"""Enrutado de eventos de Evolution.

El agente se conecta con AGENT en .env (ver agents/). Además puedes registrar lógica propia:

    @on_message
    async def guardar_en_crm(msg: IncomingMessage, ctx: Context): ...

    @on_event("connection.update")
    async def estado(event: WebhookEvent, ctx: Context): ...
"""

import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from redis.asyncio import Redis

from . import pipeline
from .agents import Agent
from .config import Settings
from .conversation import Handoff, MessageBuffer, SpamGuard, Store
from .evolution import EvolutionClient, IncomingMessage, WebhookEvent
from .integrations.chatwoot import ChatwootClient
from .shop import ShopStore, extract_customer
from .telegram import TelegramClient, TelegramError
from .channels import TELEGRAM

if TYPE_CHECKING:
    from .payments import Reader

log = logging.getLogger(__name__)


@dataclass
class Context:
    evolution: EvolutionClient
    redis: Redis
    settings: Settings
    store: Store
    handoff: Handoff
    buffer: MessageBuffer
    spam: SpamGuard
    shop: ShopStore
    agent: Agent | None = None
    chatwoot: ChatwootClient | None = None
    receipts: "Reader | None" = None  # None: los comprobantes se revisan solo a mano
    telegram: TelegramClient | None = None

    def channel(self, instance: str) -> EvolutionClient | TelegramClient:
        """Por dónde se le escribe a un chat de esa instancia."""
        if instance != TELEGRAM:
            return self.evolution
        if self.telegram is None:
            raise TelegramError(400, "Telegram está desactivado: falta TELEGRAM_BOT_TOKEN")
        return self.telegram


MessageHandler = Callable[[IncomingMessage, Context], Awaitable[None]]
EventHandler = Callable[[WebhookEvent, Context], Awaitable[None]]

_message_handlers: list[MessageHandler] = []
_event_handlers: dict[str, list[EventHandler]] = defaultdict(list)


def on_message(fn: MessageHandler) -> MessageHandler:
    """Se ejecuta por cada mensaje entrante de un cliente (no los enviados por ti)."""
    _message_handlers.append(fn)
    return fn


def on_event(name: str) -> Callable[[EventHandler], EventHandler]:
    """Se ejecuta para un evento concreto de Evolution (`*` = todos)."""

    def deco(fn: EventHandler) -> EventHandler:
        _event_handlers[name.lower().replace("_", ".")].append(fn)
        return fn

    return deco


async def dispatch(event: WebhookEvent, ctx: Context) -> None:
    name = event.normalized_event
    for handler in [*_event_handlers.get(name, []), *_event_handlers.get("*", [])]:
        await _safe(handler, event, ctx)

    if name not in ("messages.upsert", "send.message"):
        return
    msg = IncomingMessage.from_event(event)
    if msg is None or not msg.message_id:
        return
    if msg.from_me or name == "messages.upsert":
        await receive(msg, ctx)


async def receive(msg: IncomingMessage, ctx: Context) -> None:
    """Un mensaje de cualquier canal."""
    # Evolution puede reintentar o enviar el mismo mensaje en dos eventos, y Telegram repetir los últimos: deduplicamos
    if not await ctx.redis.set(f"wa:seen:{msg.instance}:{msg.message_id}", 1, nx=True, ex=86400):
        return
    if msg.from_me:
        await _safe(pipeline.on_outgoing, msg, ctx)
        return
    for handler in _message_handlers:
        await _safe(handler, msg, ctx)
    await _safe(pipeline.on_incoming, msg, ctx)


async def _safe(handler: Callable[..., Awaitable[None]], *args: object) -> None:
    try:
        await handler(*args)
    except Exception:
        log.exception("Error en handler %s", getattr(handler, "__name__", handler))


# ------------------------------------------------------------------
# Handlers incluidos
# ------------------------------------------------------------------
@on_message
async def log_message(msg: IncomingMessage, ctx: Context) -> None:
    log.info("[%s] %s (%s): %s", msg.instance, msg.push_name, msg.number, msg.text or f"<{msg.message_type}>")


@on_message
async def save_customer(msg: IncomingMessage, ctx: Context) -> None:
    """Crea o completa la ficha del cliente con cada mensaje, también si lo atiende un humano."""
    if msg.phone and pipeline.is_customer_chat(msg, ctx.settings):
        await ctx.shop.customer_wrote(msg.phone, (msg.push_name or "")[:80], extract_customer(msg.text))


@on_event("connection.update")
async def log_connection(event: WebhookEvent, ctx: Context) -> None:
    state = (event.data or {}).get("state") if isinstance(event.data, dict) else None
    log.info("[%s] conexión: %s", event.instance, state)
