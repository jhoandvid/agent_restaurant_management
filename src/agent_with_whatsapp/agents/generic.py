from datetime import UTC, datetime, timedelta

from ..config import Settings
from .base import Reply, Turn
from .guided import case_reply, wants_menu


class GenericAgent:
    """Responde con AGENT_GENERIC_MESSAGE, como máximo una vez cada AGENT_GENERIC_COOLDOWN_HOURS por chat.

    Si piden la carta, la envía siempre; y pasa al equipo reclamos, cancelaciones y cambios.
    """

    def __init__(self, settings: Settings) -> None:
        self.message = settings.agent_generic_message
        self.cooldown = timedelta(hours=settings.agent_generic_cooldown_hours)

    async def reply(self, turn: Turn) -> Reply | None:
        if escalated := case_reply(turn.text, orders=True):
            return escalated  # no puede ver pedidos: todo lo decide el equipo
        if turn.desk and wants_menu(turn.text):
            turn.desk.send_menu = True
            turn.desk.products = await turn.desk.menu()  # solo se escribe si falta el PDF
            return Reply(text="¡Claro! Aquí tienes nuestra carta 😊")
        now = datetime.now(UTC)
        for item in reversed(turn.history):
            if item.role in ("assistant", "human") and item.created_at and now - item.created_at < self.cooldown:
                return None  # ya se respondió hace poco en este chat
        return Reply(text=self.message)
