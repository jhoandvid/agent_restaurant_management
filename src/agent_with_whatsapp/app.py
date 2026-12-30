import asyncio
import logging
import re
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from redis.asyncio import Redis

from . import handlers, pipeline, resume, webchat
from .agents import load_agent
from .conversation.cases import release
from .conversation.routes import create_inbox_router
from .conversation import Handoff, MemoryStore, MessageBuffer, PostgresStore, SpamGuard, Store
from .integrations.chatwoot import ChatwootClient, chat_ids_from_chatwoot
from .config import get_settings
from .evals import Evaluations, create_evals_router
from .evolution import EvolutionClient, EvolutionError, WebhookEvent
from .shop import MemoryShop, PostgresShop, create_router
from .shop.routes import WEB_DIR
from .telegram import TelegramClient, poll
from .payments import create_payments_router, load_reader

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("agent_with_whatsapp")
evaluations = Evaluations()
logging.getLogger("httpx").setLevel(logging.WARNING)


class _RedactTokenFilter(logging.Filter):
    """Evita que el ?token= del webhook quede escrito en los logs de acceso."""

    _pattern = re.compile(r"(token=)[^&\s\"]+")

    def filter(self, record: logging.LogRecord) -> bool:
        if record.args:
            record.args = tuple(
                self._pattern.sub(r"\1***", a) if isinstance(a, str) else a for a in record.args
            )
        return True


logging.getLogger("uvicorn.access").addFilter(_RedactTokenFilter())


def require_api_key(x_api_key: str = Header(default="")) -> None:
    if not secrets.compare_digest(x_api_key, settings.app_api_key):
        raise HTTPException(status_code=401, detail="invalid api key")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    evolution = EvolutionClient(settings.evolution_base_url, settings.evolution_api_key, settings.evolution_instance)
    redis = Redis.from_url(settings.redis_url, decode_responses=True)

    store: Store
    if settings.database_url:
        store = await PostgresStore.connect(settings.database_url)
        app.state.shop = await PostgresShop.create(store.pool)
    else:
        log.warning("DATABASE_URL vacío: el historial y los pedidos se guardan en memoria y se pierden al reiniciar")
        store = MemoryStore()
        app.state.shop = MemoryShop()

    agent = load_agent(settings)
    chatwoot = (
        ChatwootClient(settings.chatwoot_url_internal, settings.chatwoot_account_id, settings.chatwoot_api_token)
        if settings.chatwoot_enabled
        else None
    )
    ctx = handlers.Context(
        evolution=evolution,
        redis=redis,
        settings=settings,
        store=store,
        handoff=Handoff(redis, int(settings.handoff_ttl_hours * 3600)),
        spam=SpamGuard(
            redis, settings.spam_max_messages, settings.spam_window_seconds, settings.spam_max_off_topic,
            settings.spam_pause_minutes,
        ),
        buffer=MessageBuffer(redis, settings.agent_debounce_seconds, settings.agent_max_retries),
        agent=agent,
        chatwoot=chatwoot,
        shop=app.state.shop,
        receipts=load_reader(settings),
        telegram=TelegramClient(settings.telegram_bot_token) if settings.telegram_bot_token else None,
    )
    app.state.ctx = ctx
    app.state.web_chat = web_chat = webchat.WebChat(settings)
    log.info("Chat web: %s", type(web_chat.agent).__name__ if web_chat.agent else "desactivado")

    stop = asyncio.Event()
    tasks: list[asyncio.Task] = []
    if settings.auto_create_instance:
        tasks.append(asyncio.create_task(ensure_instance(evolution)))
    if settings.human_reply_minutes:
        tasks.append(asyncio.create_task(resume.watch(ctx, web_chat)))
    if ctx.telegram:
        tasks.append(asyncio.create_task(poll(ctx, ctx.telegram)))
    if chatwoot:
        tasks.append(asyncio.create_task(ensure_chatwoot_webhook(chatwoot)))
    if agent:
        log.info("Agente activo: %s", type(agent).__name__)
        if settings.allowed_numbers:
            log.warning("AGENT_ALLOWED_NUMBERS activo: solo responde a %s", ", ".join(sorted(settings.allowed_numbers)))
        tasks.append(asyncio.create_task(pipeline.worker(ctx, stop)))
    else:
        log.info("Sin agente (AGENT=none): solo se reciben y registran eventos")

    yield

    stop.set()
    await evaluations.stop()
    await asyncio.sleep(0.6)
    for t in tasks:
        t.cancel()
    if chatwoot:
        await chatwoot.close()
    if agent and hasattr(agent, "close"):
        await agent.close()
    if web_chat.agent and hasattr(web_chat.agent, "close"):
        await web_chat.agent.close()
    if ctx.receipts:
        await ctx.receipts.close()
    await store.close()
    await evolution.close()
    if ctx.telegram:
        await ctx.telegram.close()
    await redis.aclose()


async def ensure_chatwoot_webhook(chatwoot: ChatwootClient, retries: int = 30) -> None:
    """Chatwoot avisa a la app al resolver una conversación -> el bot vuelve a responder en ese chat."""
    url = f"{settings.app_url_internal.rstrip('/')}/webhook/chatwoot?token={settings.webhook_secret}"
    for _ in range(retries):
        try:
            await chatwoot.ensure_webhook(url, ["conversation_status_changed"])
            return
        except Exception as exc:  # noqa: BLE001 - Chatwoot puede tardar en arrancar
            log.debug("Chatwoot no disponible (%s), reintentando…", exc)
            await asyncio.sleep(5)
    log.error("No se pudo registrar el webhook en Chatwoot")


async def ensure_instance(evolution: EvolutionClient, retries: int = 30, delay: float = 2.0) -> None:
    """Crea la instancia si no existe. Reintenta mientras Evolution termina de arrancar."""
    name = evolution.instance
    for _ in range(retries):
        try:
            state = await evolution.connection_state()
            log.info("Instancia '%s' existe (estado: %s)", name, state.get("instance", {}).get("state"))
            return
        except EvolutionError as exc:
            if exc.status_code == 404:
                await evolution.create_instance()
                log.warning(
                    "Instancia '%s' creada. Escanea el QR en http://localhost:7401/manager "
                    "o con: uv run evo qr && open qr.png",
                    name,
                )
                return
            log.debug("Evolution respondió %s, reintentando…", exc.status_code)
        except Exception as exc:  # noqa: BLE001 - Evolution aún no está listo
            log.debug("Evolution no disponible (%s), reintentando…", exc)
        await asyncio.sleep(delay)
    log.error("No se pudo verificar/crear la instancia '%s' en Evolution", name)


app = FastAPI(title="Agent with WhatsApp", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(create_router(settings.restaurant_name, require_api_key))
app.include_router(create_inbox_router(require_api_key))
app.include_router(webchat.router)
app.include_router(webchat.orders_router)
app.include_router(create_payments_router(require_api_key))
app.include_router(create_evals_router(require_api_key, evaluations))
app.mount("/static", StaticFiles(directory=WEB_DIR / "static", check_dir=False), name="static")


def _ctx(request: Request) -> handlers.Context:
    return request.app.state.ctx


def _telegram_state(client: TelegramClient | None) -> str:
    if client is None:
        return "off"
    return "error" if client.problem else "open" if client.username else "connecting"


@app.get("/api/admin/telegram", dependencies=[Depends(require_api_key)])
async def telegram_status(request: Request) -> dict[str, str]:
    client = _ctx(request).telegram
    return {"state": _telegram_state(client), "username": client.username if client else "", "problem": client.problem if client else ""}


@app.get("/health")
async def health(request: Request) -> dict[str, Any]:
    """Público y sin detalles internos."""
    ctx = _ctx(request)
    try:
        redis_ok = bool(await ctx.redis.ping())
    except Exception:  # noqa: BLE001
        redis_ok = False
    try:
        state = (await ctx.evolution.connection_state()).get("instance", {}).get("state", "unknown")
    except Exception:  # noqa: BLE001
        state = "unavailable"
    return {"status": "ok" if redis_ok else "degraded", "redis": redis_ok, "whatsapp": state, "telegram": _telegram_state(ctx.telegram)}


@app.post("/webhook/evolution")
@app.post("/webhook/evolution/{event_path}")
async def evolution_webhook(
    request: Request,
    background: BackgroundTasks,
    event_path: str | None = None,
    token: str = Query(default=""),
) -> dict[str, bool]:
    if not secrets.compare_digest(token, settings.webhook_secret):
        raise HTTPException(status_code=401, detail="invalid token")

    payload = await request.json()
    if event_path and "event" not in payload:
        payload["event"] = event_path
    event = WebhookEvent.model_validate(payload)

    # Respondemos rápido a Evolution y procesamos en segundo plano
    background.add_task(handlers.dispatch, event, _ctx(request))
    return {"received": True}


@app.post("/webhook/chatwoot")
async def chatwoot_webhook(request: Request, token: str = Query(default="")) -> dict[str, Any]:
    """Al resolver una conversación en Chatwoot, el bot vuelve a atender ese chat."""
    if not secrets.compare_digest(token, settings.webhook_secret):
        raise HTTPException(status_code=401, detail="invalid token")
    payload = await request.json()
    released = 0
    if payload.get("event") == "conversation_status_changed" and payload.get("status") == "resolved":
        for chat_id in chat_ids_from_chatwoot(payload):
            await _ctx(request).spam.clear_chat(chat_id)
            resolved = await _ctx(request).store.resolve_case(chat_id)
            released += await _ctx(request).handoff.release_chat(chat_id) or int(resolved)
        if released:
            log.info("Chatwoot resolvió la conversación %s: bot reactivado", payload.get("id"))
    return {"released": released}


# ---------------- Endpoints de administración (header X-API-Key) ----------------
@app.get("/handoff", dependencies=[Depends(require_api_key)])
async def list_handoffs(request: Request) -> list[dict[str, Any]]:
    """Chats donde el bot está en silencio porque los atiende un humano."""
    return await _ctx(request).handoff.list_active()


@app.post("/handoff/{instance}/{chat_id}", dependencies=[Depends(require_api_key)])
async def start_handoff(instance: str, chat_id: str, request: Request) -> dict[str, bool]:
    await _ctx(request).handoff.activate(instance, chat_id, "Manual")
    return {"active": True}


@app.delete("/handoff/{instance}/{chat_id}", dependencies=[Depends(require_api_key)])
async def end_handoff(instance: str, chat_id: str, request: Request) -> dict[str, bool]:
    """Devuelve el chat al bot."""
    return {"released": await release(_ctx(request), instance, chat_id)}


class SendText(BaseModel):
    number: str
    text: str
    instance: str | None = None


@app.post("/send/text", dependencies=[Depends(require_api_key)])
async def send_text(body: SendText, request: Request) -> Any:
    ctx = _ctx(request)
    instance = body.instance or settings.evolution_instance
    chat_id = body.number if "@" in body.number else f"{body.number.lstrip('+')}@s.whatsapp.net"
    # Enviado por el sistema, no por un humano: no debe silenciar al bot
    await ctx.handoff.expect_bot_message(instance, chat_id, body.text)
    try:
        res = await ctx.evolution.send_text(body.number, body.text, instance=instance)
    except EvolutionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.body) from exc
    if isinstance(res, dict) and (msg_id := res.get("key", {}).get("id")):
        await ctx.handoff.mark_bot_message(instance, msg_id)
    return res
