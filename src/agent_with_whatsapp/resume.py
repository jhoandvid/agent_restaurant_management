"""El bot retoma los chats que quedaron en manos del equipo si nadie le responde al cliente a tiempo.

Un caso abierto sigue abierto y en rojo: el bot acompaña al cliente, pero el reclamo o la cancelación los resuelve una
persona. En cuanto alguien del equipo escribe, el bot vuelve a callar.
"""

import asyncio
import logging
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from .agents.base import WEB, HistoryItem
from .conversation.cases import is_attended
from .evolution.schemas import IncomingMessage
from .outbox import send

if TYPE_CHECKING:
    from .handlers import Context
    from .webchat import WebChat

log = logging.getLogger(__name__)

EVERY = 30  # segundos entre revisiones
TOO_OLD = timedelta(hours=24)  # tras tanto silencio, escribirle de la nada sorprende: queda para el equipo
SORRY = "Perdona la demora 🙏 Sigo yo por aquí."
SORRY_CASE = (
    "Perdona la demora 🙏 El equipo todavía no ha podido escribirte, pero tu solicitud sigue abierta y la van a revisar. "
    "Mientras tanto, te ayudo yo con lo que necesites."
)
# Si lo último fue una despedida no hay nada que contestar
_CLOSING = {
    "gracias", "muchas", "mil", "ok", "okay", "vale", "listo", "dale", "bueno", "perfecto", "genial", "super", "entendido",
    "de", "acuerdo", "muy", "amable", "chao", "adios", "feliz", "dia", "tarde", "noche", "buen", "buena",
}


def _is_closing(text: str) -> bool:
    if re.fullmatch(r"\[\w+\]", text):  # un adjunto
        return False
    plain = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))
    return "?" not in text and set(re.findall(r"[a-z0-9]+", plain)) <= _CLOSING


def apology(has_case: bool) -> str:
    return SORRY_CASE if has_case else SORRY


async def watch(ctx: "Context", web: "WebChat") -> None:
    while True:
        await asyncio.sleep(EVERY)
        try:
            await sweep(ctx, web)
        except Exception:
            log.exception("Error revisando los chats sin respuesta del equipo")


async def sweep(ctx: "Context", web: "WebChat", now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    chats = {(h["instance"], h["chat_id"]) for h in await ctx.handoff.list_active()}
    chats |= {(c.instance, c.chat_id) for c in await ctx.store.chats(only_open=True)}
    for instance, chat_id in chats:
        agent = web.agent if instance == WEB else ctx.agent
        if agent is None or str(chat_id).endswith("@g.us"):
            continue
        try:
            await _resume(ctx, web, str(instance), str(chat_id), now)
        except Exception:
            log.exception("No se pudo retomar el chat %s", chat_id)


async def _resume(ctx: "Context", web: "WebChat", instance: str, chat_id: str, now: datetime) -> None:
    if await ctx.spam.paused(instance, chat_id) or not await is_attended(ctx, instance, chat_id):
        return
    chat = await ctx.store.chat(instance, chat_id)
    if chat is None:
        return
    pending = _unanswered(await ctx.store.history(instance, chat_id, 50))
    if pending:
        since = pending[0].created_at or now
    elif chat.case and (chat.human_at is None or chat.human_at < chat.case.created_at):
        since = chat.case.created_at  # espera desde que pidió ayuda, aunque no haya vuelto a escribir
    else:
        return  # el equipo ya contestó
    latest = (pending[-1].created_at if pending else None) or since
    if now - latest > TOO_OLD:
        return
    started = await ctx.handoff.started(instance, chat_id)
    if now - max(since, started or since) < timedelta(minutes=ctx.settings.human_reply_minutes):
        return

    # Con el caso se avisa una sola vez, aunque el cliente vuelva a pedir a una persona
    first_time = await ctx.handoff.resume(instance, chat_id, chat.case.created_at.isoformat() if chat.case else None)
    log.info("[%s] %s: nadie del equipo respondió, el bot retoma el chat", instance, chat_id)
    if pending and all(_is_closing(p.content) for p in pending):
        return
    if not pending:
        if first_time:
            await send(ctx, instance, chat_id, SORRY_CASE)
    elif instance == WEB:
        await web.resume(ctx, chat_id, pending, apology(chat.case is not None))
    else:
        for item in pending:
            await ctx.buffer.push(_replay(instance, chat_id, chat.phone, chat.name, item))


def _unanswered(items: list[HistoryItem]) -> list[HistoryItem]:
    pending: list[HistoryItem] = []
    for item in reversed(items):
        if item.role != "user":
            break
        pending.insert(0, item)
    return pending


def _replay(instance: str, chat_id: str, phone: str, name: str, item: HistoryItem) -> IncomingMessage:
    attachment = re.fullmatch(r"\[(\w+)\]", item.content)
    return IncomingMessage(
        instance=instance, message_id=item.message_id or "", remote_jid=chat_id, number=phone or chat_id.split("@")[0],
        from_me=False, is_group=False, push_name=name or None, message_type=attachment[1] if attachment else "conversation",
        text=None if attachment else item.content, timestamp=item.created_at or datetime.now(UTC), stored=True,
    )

