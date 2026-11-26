from ..config import Settings
from .base import Reply, Turn


class EchoAgent:
    """Agente de prueba: repite lo que recibe. Escribe 'humano' para probar el traspaso."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def reply(self, turn: Turn) -> Reply:
        if "humano" in turn.text.lower():
            return Reply(handoff=True, handoff_reason="El cliente pidió un humano")
        return Reply(text=f"Eco ({len(turn.history)} msgs de historial): {turn.text}")
