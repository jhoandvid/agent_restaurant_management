"""Chat de pedidos de la página web. La sesión es una cookie del navegador (ver shop/session.py)."""

import asyncio
import json
import logging
import time
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .agents import Agent, Reply, Turn, load_agent
from .agents.base import WEB, HistoryItem
from .agents.guided import GuidedAgent
from .config import Settings
from .conversation.cases import bot_history, count_message, is_attended, open_case
from .evolution import IncomingMessage
from .handlers import Context
from .shop import OrderDesk, OrderTracking, Product
from .shop.desk import MAX_LINES, MAX_QUANTITY
from .shop.routes import own_order
from .shop.menu_pdf import MENU_PDF, MENU_PDF_URL
from .shop.session import current_visitor, ensure_visitor, forget_visitor, is_local

log = logging.getLogger(__name__)

RATE_LIMIT, RATE_WINDOW = 30, 300  # mensajes por sesión cada 5 minutos
REPLY_TIMEOUT = 90  # segundos; menos que el bloqueo por sesión


class ChatIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    text: str = Field(min_length=1, max_length=500)
    # Carrito de la página: el chat y la carta comparten el mismo
    cart: dict[int, Annotated[int, Field(ge=1, le=MAX_QUANTITY)]] = Field(default_factory=dict, max_length=MAX_LINES)


class Profile(BaseModel):
    name: str = ""
    phone: str = ""
    address: str = ""


class ReceiptFor(BaseModel):
    """Pedido que espera un comprobante: el chat muestra el botón para enviarlo."""

    order_id: str
    number: int


async def _receipt_for(desk: OrderDesk) -> ReceiptFor | None:
    waiting = (o for o in await desk.orders(20) if o.status == "por_pagar" and o.payment != "en_revision")
    return next((ReceiptFor(order_id=o.id, number=o.number) for o in waiting), None)


class ChatOut(BaseModel):
    text: str
    products: list[Product]
    options: list[str]
    cart: dict[int, int]
    order: OrderTracking | None
    profile: Profile
    menu_pdf: str | None = None
    attended: bool = False  # lo atiende una persona o está en pausa: el bot no responde
    paused: bool = False  # en pausa por saturación (ver conversation/spam.py)
    receipt_for: ReceiptFor | None = None


class ChatMessage(BaseModel):
    role: str
    text: str
    at: datetime | None = None


class ChatHistory(BaseModel):
    messages: list[ChatMessage] = []
    profile: Profile = Profile()
    attended: bool = False
    paused: bool = False
    receipt_for: ReceiptFor | None = None
    cart: dict[int, int] | None = None  # solo si el bot lo cambió al retomar el chat


class WebChat:
    def __init__(self, settings: Settings) -> None:
        spec = settings.web_agent.strip().lower()
        if spec == "auto":
            spec = "claude" if settings.anthropic_api_key else "guided"
        self.agent: Agent | None = load_agent(settings, spec if spec in ("claude", "personal", "guided", "none") else settings.web_agent)
        self.guided = GuidedAgent(settings)
        self.daily_limit = settings.web_chat_daily_limit

    async def reply(self, turn: Turn, ctx: Context, local: bool) -> Reply:
        agent = self.agent
        if getattr(agent, "local_only", False) and not local:
            agent = None
        if agent is not None and not isinstance(agent, GuidedAgent) and await self._within_daily_limit(ctx):
            try:
                async with asyncio.timeout(REPLY_TIMEOUT):
                    reply = await agent.reply(turn)
                if reply and (reply.text or reply.handoff):
                    return reply
            except Exception:
                log.exception("Falló el agente del chat web: responde el guiado")
            if turn.desk and turn.desk.placed:  # falló después de crear el pedido: que el cliente lo sepa
                return Reply(text=f"Recibimos tu pedido #{turn.desk.placed.number}.")
        return await self.guided.reply(turn)

    async def resume(self, ctx: Context, key: str, pending: list[HistoryItem], intro: str) -> None:
        """Contesta lo que el equipo no alcanzó. La página lo recibe con su consulta periódica."""
        busy = f"web:busy:{key}"
        if not await ctx.redis.set(busy, 1, nx=True, ex=180):
            return  # acaba de escribir: ya le está respondiendo el bot
        try:
            desk = await OrderDesk.open(ctx.shop, key)
            desk.chat = (WEB, key)
            cart = dict(desk.memory.cart)
            past = await bot_history(ctx, WEB, key)
            for _ in pending:
                if past and past[-1].role == "user":
                    past.pop()
            turn = Turn(
                instance=WEB, chat_id=key, number="", contact_name=None, history=past, desk=desk,
                messages=[IncomingMessage.from_web(WEB, key, p.content) for p in pending], orders=await desk.orders(3),
            )
            reply = await self.reply(turn, ctx, local=False)
            text = reply.text or (ctx.settings.handoff_message if reply.handoff else "")
            await desk.commit()
            if desk.memory.cart != cart:  # el carrito vive en la página: se le entrega el nuevo
                await ctx.redis.set(f"web:cart:{key}", json.dumps(desk.memory.cart), ex=86400)
            await ctx.store.add(WEB, key, "assistant", await desk.with_payment(f"{intro}\n\n{text}".strip(), web=True))
            if reply.handoff:
                await open_case(ctx, WEB, key, reply.case_kind, reply.handoff_reason or turn.text, reply.order_number)
        finally:
            await ctx.redis.delete(busy)

    async def _within_daily_limit(self, ctx: Context) -> bool:
        used = await _count(ctx, f"web:daily:{time.strftime('%Y%m%d')}", 86400)
        if used == self.daily_limit + 1:
            log.warning("WEB_CHAT_DAILY_LIMIT alcanzado: el chat web sigue hoy con el agente guiado")
        return used <= self.daily_limit


async def _count(ctx: Context, key: str, ttl: int) -> int:
    async with ctx.redis.pipeline(transaction=True) as pipe:
        used, _ = await pipe.incr(key).expire(key, ttl).execute()
    return used


router = APIRouter(prefix="/api/chat")


@router.get("")
async def history(request: Request) -> ChatHistory:
    key = current_visitor(request)
    if key is None:
        return ChatHistory()
    desk = await OrderDesk.open(request.app.state.shop, key)
    items = await request.app.state.ctx.store.history(WEB, key, 50)
    cart = await request.app.state.ctx.redis.getdel(f"web:cart:{key}")
    return ChatHistory(
        messages=[ChatMessage(role=i.role, text=i.content, at=i.created_at) for i in items],
        profile=Profile(**desk.profile()), attended=await is_attended(request.app.state.ctx, WEB, key),
        paused=await request.app.state.ctx.spam.paused(WEB, key), receipt_for=await _receipt_for(desk),
        cart=json.loads(cart) if cart else None,
    )


@router.post("")
async def send(body: ChatIn, request: Request, response: Response) -> ChatOut:
    chat: WebChat | None = getattr(request.app.state, "web_chat", None)
    if chat is None or chat.agent is None:
        raise HTTPException(status_code=404, detail="El chat no está disponible.")
    ctx: Context = request.app.state.ctx
    key = ensure_visitor(request, response)
    await count_message(ctx, WEB, key)  # antes del límite: los mensajes rechazados también saturan
    if await _count(ctx, f"web:rate:{key}:{int(time.time()) // RATE_WINDOW}", RATE_WINDOW) > RATE_LIMIT:
        raise HTTPException(status_code=429, detail="Vas muy rápido. Espera unos minutos y sigue.")
    # Un mensaje a la vez por sesión: dos a la par podrían duplicar el pedido
    busy = f"web:busy:{key}"
    if not await ctx.redis.set(busy, 1, nx=True, ex=180):
        raise HTTPException(status_code=409, detail="Todavía estoy respondiendo tu mensaje anterior.")
    try:
        return await _answer(chat, ctx, request.app.state.shop, key, body, is_local(request))
    finally:
        await ctx.redis.delete(busy)


async def _answer(chat: WebChat, ctx: Context, shop: Any, key: str, body: ChatIn, local: bool) -> ChatOut:
    desk = await OrderDesk.open(shop, key)
    desk.memory.cart = dict(body.cart)
    desk.chat = (WEB, key)
    if await is_attended(ctx, WEB, key):
        await desk.commit()
        await ctx.store.set_contact(WEB, key, desk.memory.phone, desk.memory.name)
        await ctx.store.add(WEB, key, "user", body.text)
        return ChatOut(
            text="", products=[], options=[], cart=desk.memory.cart, order=None, profile=Profile(**desk.profile()),
            attended=True, paused=await ctx.spam.paused(WEB, key), receipt_for=await _receipt_for(desk),
        )
    msg = IncomingMessage.from_web(WEB, key, body.text)
    past = await bot_history(ctx, WEB, key)
    turn = Turn(
        instance=WEB, chat_id=key, number="", contact_name=None, messages=[msg], history=past, desk=desk,
        orders=await desk.orders(3),
    )
    reply = await chat.reply(turn, ctx, local)
    text = reply.text or (ctx.settings.handoff_message if reply.handoff else "")
    text = await desk.with_payment(text, web=True)
    await desk.commit()
    try:
        await ctx.store.set_contact(WEB, key, desk.memory.phone, desk.memory.name)
        await ctx.store.add(WEB, key, "user", body.text)
        await ctx.store.add(WEB, key, "assistant", text)
        if desk.off_topic:
            await ctx.spam.off_topic(WEB, key)
    except Exception:  # el pedido ya pudo quedar hecho: no perder la respuesta
        log.exception("No se pudo guardar el historial del chat web")
    if reply.handoff:
        await open_case(ctx, WEB, key, reply.case_kind, reply.handoff_reason or body.text, reply.order_number)
    linked = desk.placed or desk.shown
    paused = await ctx.spam.paused(WEB, key)
    return ChatOut(
        text=text, products=desk.products, options=desk.options, cart=desk.memory.cart,
        order=OrderTracking(**linked.model_dump()) if linked else None, profile=Profile(**desk.profile()),
        attended=reply.handoff or paused, paused=paused, receipt_for=await _receipt_for(desk), menu_pdf=MENU_PDF_URL if desk.send_menu and MENU_PDF.is_file() else None,
    )


@router.delete("", status_code=204)
async def forget(request: Request, response: Response) -> None:
    """Olvida la conversación y los datos de este navegador. Los pedidos ya hechos siguen en el restaurante."""
    if key := current_visitor(request):
        await request.app.state.shop.delete_chat_state(key)
        await request.app.state.ctx.store.clear(WEB, key)
    forget_visitor(response)


# ---------------- Ayuda con un pedido, desde su página de seguimiento ----------------
orders_router = APIRouter()
_HELP = {"cancelacion": "Quiero cancelarlo.", "cambio": "Quiero cambiarlo.", "reclamo": "Tengo un problema con este pedido."}


class HelpIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    kind: Literal["cancelacion", "cambio", "reclamo"]
    text: str = Field(default="", max_length=500)


@orders_router.post("/api/orders/{order_id}/help", status_code=204)
async def order_help(order_id: str, body: HelpIn, request: Request) -> None:
    """Deja un caso para el equipo; la conversación sigue en el chat de la página."""
    desk, order = await own_order(request, order_id)
    ctx: Context = request.app.state.ctx
    if await _count(ctx, f"web:rate:{desk.key}:{int(time.time()) // RATE_WINDOW}", RATE_WINDOW) > RATE_LIMIT:
        raise HTTPException(status_code=429, detail="Vas muy rápido. Espera unos minutos y sigue.")
    text = f"Pedido #{order.number}: {_HELP[body.kind]} {body.text}".strip()
    await ctx.store.set_contact(WEB, desk.key, desk.memory.phone, desk.memory.name)
    await open_case(ctx, WEB, desk.key, body.kind, body.text or _HELP[body.kind], order.number)
    await ctx.store.add(WEB, desk.key, "user", text)
