from datetime import UTC, datetime, timedelta

from ..config import Settings
from .base import Reply, Turn


class GenericAgent:
    """Responde con AGENT_GENERIC_MESSAGE, como máximo una vez cada AGENT_GENERIC_COOLDOWN_HOURS por chat."""

    def __init__(self, settings: Settings) -> None:
        self.message = settings.agent_generic_message
        self.cooldown = timedelta(hours=settings.agent_generic_cooldown_hours)

    async def reply(self, turn: Turn) -> Reply | None:
        now = datetime.now(UTC)
        for item in reversed(turn.history):
            if item.role in ("assistant", "human") and item.created_at and now - item.created_at < self.cooldown:
                return None  # ya se respondió hace poco en este chat
        return Reply(text=self.message)
