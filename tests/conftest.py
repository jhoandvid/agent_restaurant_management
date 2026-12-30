import os

# Valores de prueba (no se usa el .env real)
os.environ.update(
    EVOLUTION_API_KEY="test-evolution-key",
    WEBHOOK_SECRET="test-webhook-secret-0123456789",
    APP_API_KEY="test-app-api-key-0123456789abc",
    DATABASE_URL="",
    AGENT="none",
    WEB_AGENT="auto",
    ANTHROPIC_API_KEY="",
    CLAUDE_CODE_OAUTH_TOKEN="",
    CHATWOOT_ACCOUNT_ID="",
    CHATWOOT_API_TOKEN="",
)

from dataclasses import dataclass, field  # noqa: E402
from typing import Any  # noqa: E402

import fakeredis  # noqa: E402
import pytest  # noqa: E402

from agent_with_whatsapp.config import Settings  # noqa: E402
from agent_with_whatsapp.conversation import Handoff, MemoryStore, MessageBuffer, SpamGuard  # noqa: E402
from agent_with_whatsapp.evolution import WebhookEvent  # noqa: E402
from agent_with_whatsapp.handlers import Context  # noqa: E402
from agent_with_whatsapp.shop import MemoryShop  # noqa: E402


@dataclass
class FakeEvolution:
    """Registra los envíos en vez de llamar a Evolution."""

    instance: str = "main"
    sent: list[dict[str, Any]] = field(default_factory=list)
    counter: int = 0

    async def send_text(self, number: str, text: str, instance: str | None = None, **kw: Any) -> dict:
        self.counter += 1
        self.sent.append({"number": number, "text": text, "instance": instance})
        return {"key": {"id": f"BOT{self.counter}", "remoteJid": number, "fromMe": True}}

    async def send_media(self, number: str, media: str, mediatype: str = "image", *, caption: str = "",
                         file_name: str | None = None, instance: str | None = None, **kw: Any) -> dict:
        self.counter += 1
        self.sent.append({"number": number, "text": caption, "instance": instance, "file": file_name, "media": media})
        return {"key": {"id": f"BOT{self.counter}", "remoteJid": number, "fromMe": True}}

    async def mark_as_read(self, *a: Any, **kw: Any) -> None: ...
    async def send_presence(self, *a: Any, **kw: Any) -> None: ...


@pytest.fixture
def redis():
    return fakeredis.FakeAsyncRedis(decode_responses=True)


@pytest.fixture
def settings():
    return Settings(agent_debounce_seconds=0, agent_history_limit=10)  # type: ignore[call-arg]


@pytest.fixture
def ctx(redis, settings):
    return Context(
        evolution=FakeEvolution(),  # type: ignore[arg-type]
        redis=redis,
        settings=settings,
        store=MemoryStore(),
        shop=MemoryShop(),
        handoff=Handoff(redis, 3600),
        spam=SpamGuard(redis, 0, 60, 3, 5),  # sin límite de mensajes: las pruebas escriben muy rápido
        buffer=MessageBuffer(redis, settings.agent_debounce_seconds, max_retries=2),
    )


def wa_event(text: str, msg_id: str, *, number: str = "573001112233", from_me: bool = False,
             event: str = "messages.upsert", group: bool = False) -> WebhookEvent:
    jid = f"{number}-123@g.us" if group else f"{number}@s.whatsapp.net"
    return WebhookEvent.model_validate({
        "event": event,
        "instance": "main",
        "data": {
            "key": {"remoteJid": jid, "fromMe": from_me, "id": msg_id},
            "pushName": "Ana",
            "message": {"conversation": text},
            "messageType": "conversation",
            "messageTimestamp": 1764160000,
        },
    })
