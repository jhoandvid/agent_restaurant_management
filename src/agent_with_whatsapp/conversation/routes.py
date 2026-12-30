"""Bandeja del panel: /api/admin/conversations (header X-API-Key)."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ..agents.base import WEB, HistoryItem, Role
from ..channels import TELEGRAM, ChannelError, channel_name
from ..shop import BotSettings, Customer, Order, OrderDesk, OrderFilter
from .cases import Case, Chat, State, manual_waiting, release, set_bot
from .spam import Pause
from ..pipeline import desk_key
from ..shop.routes import file_type
from ..telegram import file_of

log = logging.getLogger(__name__)

HISTORY = 200  # mensajes que se muestran
_FIRST = datetime.min.replace(tzinfo=UTC)


class ConversationOut(BaseModel):
    instance: str
    chat_id: str
    web: bool
    channel: Literal["web", "telegram", "whatsapp"]
    name: str
    phone: str
    last_role: Role | None
    last_text: str
    last_at: datetime | None
    state: State
    waiting_since: datetime | None
    case: Case | None
    bot_back: bool = False  # hay caso, pero nadie respondió a tiempo y el bot sigue conversando
    pause: Pause | None  # la última en 24 h, aunque ya haya terminado


class ConversationPage(BaseModel):
    items: list[ConversationOut]
    total: int
    counts: dict[State, int]  # con la misma búsqueda, sin aplicar el filtro de estado


class MessageOut(BaseModel):
    role: Role
    text: str
    at: datetime | None
    file: str | None = None  # adjunto que se puede ver desde el panel (Telegram)


class ConversationDetail(BaseModel):
    conversation: ConversationOut
    messages: list[MessageOut]
    customer: Customer | None
    orders: list[Order]
    reachable: bool  # False: el cliente web borró sus datos y ya no puede leer respuestas


class Filters(BaseModel):
    state: Literal["", "attention", "in_progress", "taken", "saturated", "normal"] = ""
    q: str = Field(default="", max_length=80)
    limit: int = Field(default=30, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=10_000_000)


class BotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class MessageIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    text: str = Field(min_length=1, max_length=2000)


def _channel(instance: str) -> Literal["web", "telegram", "whatsapp"]:
    return "web" if instance == WEB else "telegram" if instance == TELEGRAM else "whatsapp"


def _phone(chat: Chat) -> str:
    number, _, server = chat.chat_id.partition("@")
    return chat.phone or (number if server == "s.whatsapp.net" and number.isdecimal() else "")


def _out(chat: Chat, silent: bool, pause: Pause | None, manual: datetime | None = None) -> ConversationOut:
    """`manual`: con el bot apagado, desde cuándo espera a que alguien del equipo le conteste."""
    out = ConversationOut(
        instance=chat.instance, chat_id=chat.chat_id, web=chat.instance == WEB, channel=_channel(chat.instance), name=chat.name, phone=_phone(chat),
        last_role=chat.last_role, last_text=chat.last_text, last_at=chat.last_at, state=chat.state(silent, bool(pause and pause.active)),
        waiting_since=chat.waiting_since, case=chat.case, pause=pause,
    )
    if manual and out.waiting_since is None:
        out.state, out.waiting_since = "attention", manual
    return out


def _file(instance: str, item: HistoryItem) -> str | None:
    return item.message_id if instance == TELEGRAM and item.role == "user" and file_of(item.message_id) else None


def _matches(c: ConversationOut, q: str) -> bool:
    text = q.strip().lower()
    digits = "".join(ch for ch in text if ch.isdecimal())
    haystack = (c.name, c.last_text, c.case.reason if c.case else "")
    return not text or any(text in v.lower() for v in haystack) or bool(digits and digits in c.phone)


def _order(c: ConversationOut) -> tuple[int, float]:
    """Rojos primero (el que más espera arriba); luego en atención y saturando; el resto, por actividad."""
    if c.waiting_since:
        return 0, c.waiting_since.timestamp()
    return (1 if c.state in ("in_progress", "saturated") else 2), -(c.last_at or _FIRST).timestamp()


async def attention_count(request: Request) -> int:
    """Quienes esperan respuesta del equipo y quienes están saturando al bot sin que nadie los haya tomado."""
    ctx = getattr(request.app.state, "ctx", None)
    if ctx is None:
        return 0
    if not (await ctx.shop.bot_settings()).enabled:
        chats = await ctx.store.chats()
        manual = await manual_waiting(ctx, chats)
        return sum(c.waiting_since is not None or (c.instance, c.chat_id) in manual for c in chats)
    cases = await ctx.store.chats(only_open=True)
    with_team = {(c.instance, c.chat_id) for c in cases} | await _silent(ctx)
    saturated = sum(pause.active and key not in with_team for key, pause in (await ctx.spam.all()).items())
    return saturated + sum(c.waiting_since is not None for c in cases)


async def _silent(ctx: Any) -> set[tuple[str, str]]:
    return {(h["instance"], h["chat_id"]) for h in await ctx.handoff.list_active()}


def create_inbox_router(require_api_key: Callable[..., None]) -> APIRouter:
    router = APIRouter(prefix="/api/admin/conversations", dependencies=[Depends(require_api_key)])

    async def find(request: Request, instance: str, chat_id: str) -> ConversationOut:
        ctx = request.app.state.ctx
        chat = await ctx.store.chat(instance, chat_id)
        if chat is None:
            raise HTTPException(status_code=404, detail="No existe esta conversación")
        manual = (await manual_waiting(ctx, [chat])).get((instance, chat_id))
        out = _out(chat, await ctx.handoff.is_active(instance, chat_id), await ctx.spam.get(instance, chat_id), manual)
        return await with_bot(ctx, out)

    async def with_bot(ctx: Any, c: ConversationOut) -> ConversationOut:
        c.bot_back = c.case is not None and await ctx.handoff.resumed(c.instance, c.chat_id)
        return c

    async def reachable(request: Request, c: ConversationOut) -> bool:
        return not c.web or await request.app.state.shop.chat_state(c.chat_id) is not None

    @router.get("")
    async def list_conversations(request: Request, filters: Annotated[Filters, Query()]) -> ConversationPage:
        ctx = request.app.state.ctx
        silent, pauses = await _silent(ctx), await ctx.spam.all()
        chats = await ctx.store.chats()
        manual = await manual_waiting(ctx, chats)
        found = [_out(c, (k := (c.instance, c.chat_id)) in silent, pauses.get(k), manual.get(k)) for c in chats]
        found = [c for c in found if _matches(c, filters.q)]
        counts: dict[State, int] = {}
        for c in found:
            counts[c.state] = counts.get(c.state, 0) + 1
        items = sorted((c for c in found if filters.state in ("", c.state)), key=_order)
        return ConversationPage(
            items=[await with_bot(ctx, c) for c in items[filters.offset : filters.offset + filters.limit]], total=len(items), counts=counts
        )

    @router.get("/{instance}/{chat_id}")
    async def detail(instance: str, chat_id: str, request: Request) -> ConversationDetail:
        c = await find(request, instance, chat_id)
        shop = request.app.state.shop
        if c.channel != "whatsapp":  # el teléfono lo escribió el cliente: solo se muestran los pedidos hechos en ese chat
            key = chat_id if c.web else desk_key(instance, chat_id)
            customer, orders = None, await (await OrderDesk.open(shop, key)).orders(10)
        else:
            customer = await shop.customer(c.phone) if c.phone else None
            orders = (await shop.orders(OrderFilter(phone=c.phone[:15], limit=10))).items if c.phone else []
        history = await request.app.state.ctx.store.history(instance, chat_id, HISTORY)
        return ConversationDetail(
            conversation=c, customer=customer, orders=orders, reachable=await reachable(request, c),
            messages=[MessageOut(role=h.role, text=h.content, at=h.created_at, file=_file(instance, h)) for h in history],
        )

    @router.get("/{instance}/{chat_id}/file")
    async def file(instance: str, chat_id: str, request: Request, id: Annotated[str, Query(max_length=300)]) -> Response:
        """Adjunto de un mensaje de ese chat. En WhatsApp el equipo lo abre en el teléfono; en Telegram no hay dónde."""
        history = await request.app.state.ctx.store.history(instance, chat_id, HISTORY)
        if not any(_file(instance, h) == id for h in history):
            raise HTTPException(status_code=404, detail="No existe este archivo")
        try:
            data = await request.app.state.ctx.telegram.download(id)
        except (AttributeError, ChannelError, httpx.HTTPError) as exc:
            log.error("No se pudo descargar un adjunto de %s: %s", chat_id, type(exc).__name__)
            raise HTTPException(status_code=502, detail="Telegram no entregó el archivo.") from exc
        # Lo envió un desconocido: solo tipos que el navegador no puede ejecutar; el resto, como descarga
        mime = file_type(data) or ("audio/ogg" if data[:4] == b"OggS" else "application/octet-stream")
        return Response(data, media_type=mime, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @router.post("/{instance}/{chat_id}/messages", status_code=204)
    async def reply(instance: str, chat_id: str, body: MessageIn, request: Request) -> None:
        ctx = request.app.state.ctx
        c = await find(request, instance, chat_id)
        if not await reachable(request, c):
            raise HTTPException(status_code=409, detail="El cliente borró sus datos: ya no puede leer respuestas aquí.")
        await ctx.handoff.activate(instance, chat_id, "Respondió el equipo")  # antes de enviar: que el bot no se cruce
        msg_id = None if c.web else await _send(ctx, instance, chat_id, body.text)
        await ctx.store.add(instance, chat_id, "human", body.text, msg_id)

    @router.post("/{instance}/{chat_id}/take", status_code=204)
    async def take(instance: str, chat_id: str, request: Request) -> None:
        await find(request, instance, chat_id)
        await request.app.state.ctx.handoff.activate(instance, chat_id, "Lo tomó el equipo")

    @router.post("/{instance}/{chat_id}/resolve", status_code=204)
    async def resolve(instance: str, chat_id: str, request: Request) -> None:
        await find(request, instance, chat_id)
        await release(request.app.state.ctx, instance, chat_id)

    bot = APIRouter(prefix="/api/admin/bot-settings", dependencies=[Depends(require_api_key)])

    @bot.get("")
    async def get_bot(request: Request) -> BotSettings:
        return await request.app.state.shop.bot_settings()

    @bot.put("")
    async def put_bot(body: BotIn, request: Request) -> BotSettings:
        """Enciende o apaga el bot en WhatsApp y en la web."""
        settings = await set_bot(request.app.state.ctx, body.enabled)
        log.warning("Bot %s desde el panel", "encendido" if settings.enabled else "apagado")
        return settings

    both = APIRouter()
    both.include_router(router)
    both.include_router(bot)
    return both


async def _send(ctx: Any, instance: str, chat_id: str, text: str) -> str | None:
    # Evolution avisará de este mismo mensaje: así no se guarda dos veces
    await ctx.handoff.expect_bot_message(instance, chat_id, text)
    try:
        res = await ctx.channel(instance).send_text(chat_id, text, instance=instance)
    except (ChannelError, httpx.HTTPError) as exc:
        log.error("No se pudo enviar la respuesta del panel a %s: %s", chat_id, exc)
        raise HTTPException(
            status_code=502, detail=f"{channel_name(instance)} no recibió el mensaje. Revisa que esté conectado e intenta de nuevo."
        ) from exc
    msg_id = (res.get("key") or {}).get("id") if isinstance(res, dict) else None
    if msg_id:
        await ctx.handoff.mark_bot_message(instance, msg_id)
    return msg_id
