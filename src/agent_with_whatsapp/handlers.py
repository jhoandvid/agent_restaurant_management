"""Registro de handlers. Aquí conectas tu lógica (agente, CRM, base de datos, etc.).

Uso:
    @on_message
    async def responder(msg: IncomingMessage, ctx: Context): ...

    @on_event("connection.update")
    async def estado(event: WebhookEvent, ctx: Context): ...
"""

import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from redis.asyncio import Redis

from .config import Settings
from .evolution import EvolutionClient, IncomingMessage, WebhookEvent

log = logging.getLogger(__name__)


@dataclass
class Context:
    evolution: EvolutionClient
    redis: Redis
    settings: Settings


MessageHandler = Callable[[IncomingMessage, Context], Awaitable[None]]
EventHandler = Callable[[WebhookEvent, Context], Awaitable[None]]

_message_handlers: list[MessageHandler] = []
_event_handlers: dict[str, list[EventHandler]] = defaultdict(list)


def on_message(fn: MessageHandler) -> MessageHandler:
    """Se ejecuta por cada mensaje entrante (excluye los enviados por ti)."""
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

    if name != "messages.upsert":
        return
    msg = IncomingMessage.from_event(event)
    if msg is None or msg.from_me:
        return

    # Evolution puede reintentar el webhook: deduplicamos por id de mensaje
    if not await ctx.redis.set(f"wa:seen:{msg.instance}:{msg.message_id}", 1, nx=True, ex=86400):
        log.debug("Mensaje duplicado ignorado %s", msg.message_id)
        return

    for handler in _message_handlers:
        await _safe(handler, msg, ctx)


async def _safe(handler: Callable[..., Awaitable[None]], *args: object) -> None:
    try:
        await handler(*args)
    except Exception:
        log.exception("Error en handler %s", getattr(handler, "__name__", handler))


# ------------------------------------------------------------------
# Handlers de ejemplo: reemplázalos por tu lógica
# ------------------------------------------------------------------
@on_message
async def log_message(msg: IncomingMessage, ctx: Context) -> None:
    log.info("[%s] %s (%s): %s", msg.instance, msg.push_name, msg.number, msg.text or f"<{msg.message_type}>")


@on_message
async def echo(msg: IncomingMessage, ctx: Context) -> None:
    if not ctx.settings.echo_enabled or msg.is_group or not msg.text:
        return
    await ctx.evolution.send_text(msg.remote_jid, f"Eco: {msg.text}", instance=msg.instance)


@on_event("connection.update")
async def log_connection(event: WebhookEvent, ctx: Context) -> None:
    state = (event.data or {}).get("state") if isinstance(event.data, dict) else None
    log.info("[%s] conexión: %s", event.instance, state)
