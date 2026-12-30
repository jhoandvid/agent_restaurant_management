"""Chat de pedidos de la página web. La sesión es una cookie del navegador (ver shop/session.py)."""

import asyncio
import logging
import time
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .agents import Agent, Reply, Turn, load_agent
from .agents.base import WEB
from .agents.guided import GuidedAgent
from .config import Settings
from .conversation.cases import bot_history, count_message, is_attended, open_case
from .evolution import IncomingMessage
from .handlers import Context
from .shop import OrderDesk, OrderTracking, Product
from .shop.desk import MAX_LINES, MAX_QUANTITY
from .shop.routes import own_order
from .shop.menu_pdf import MENU_PDF, MENU_PDF_URL
from .shop.session import current_visitor, ensure_visitor, forget_visitor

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


class ChatMessage(BaseModel):
    role: str
    text: str
    at: datetime | None = None


class ChatHistory(BaseModel):
    messages: list[ChatMessage] = []
    profile: Profile = Profile()
    attended: bool = False
    paused: bool = False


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
    return ChatHistory(
        messages=[ChatMessage(role=i.role, text=i.content, at=i.created_at) for i in items],
        profile=Profile(**desk.profile()), attended=await is_attended(request.app.state.ctx, WEB, key),
        paused=await request.app.state.ctx.spam.paused(WEB, key),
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
        return await _answer(chat, ctx, request.app.state.shop, key, body, _is_local(request))
    finally:
        await ctx.redis.delete(busy)


def _is_local(request: Request) -> bool:
    """La página se abrió en este mismo computador, sin proxy ni túnel de por medio."""
    proxied = any(h in request.headers for h in ("x-forwarded-for", "x-forwarded-host", "forwarded", "cf-ray"))
    return request.url.hostname in ("localhost", "127.0.0.1") and not proxied


async def _answer(chat: WebChat, ctx: Context, shop: Any, key: str, body: ChatIn, local: bool) -> ChatOut:
    desk = await OrderDesk.open(shop, key)
    desk.memory.cart = dict(body.cart)
    desk.chat = (WEB, key)
    if await is_attended(ctx, WEB, key):
        await desk.commit()
        await ctx.store.add(WEB, key, "user", body.text)
        return ChatOut(
            text="", products=[], options=[], cart=desk.memory.cart, order=None, profile=Profile(**desk.profile()),
            attended=True, paused=await ctx.spam.paused(WEB, key),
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
        attended=reply.handoff or paused, paused=paused, menu_pdf=MENU_PDF_URL if desk.send_menu and MENU_PDF.is_file() else None,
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
