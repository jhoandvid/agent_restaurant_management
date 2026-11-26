import asyncio
import logging
import re
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from pydantic import BaseModel
from redis.asyncio import Redis

from . import handlers
from .config import get_settings
from .evolution import EvolutionClient, EvolutionError, WebhookEvent

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("agent_with_whatsapp")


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
    app.state.ctx = handlers.Context(evolution=evolution, redis=redis, settings=settings)
    task = asyncio.create_task(ensure_instance(evolution)) if settings.auto_create_instance else None
    yield
    if task:
        task.cancel()
    await evolution.close()
    await redis.aclose()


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
                    "Instancia '%s' creada. Escanea el QR en http://localhost:8080/manager "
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


def _ctx(request: Request) -> handlers.Context:
    return request.app.state.ctx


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
    return {"status": "ok" if redis_ok else "degraded", "redis": redis_ok, "whatsapp": state}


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


# ---------------- Endpoints utilitarios ----------------
class SendText(BaseModel):
    number: str
    text: str
    instance: str | None = None


@app.post("/send/text", dependencies=[Depends(require_api_key)])
async def send_text(body: SendText, request: Request) -> Any:
    try:
        return await _ctx(request).evolution.send_text(body.number, body.text, instance=body.instance)
    except EvolutionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.body) from exc
