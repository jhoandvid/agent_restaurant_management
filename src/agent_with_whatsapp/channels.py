"""Lo común a los canales con mensajería externa (WhatsApp por Evolution, Telegram)."""

from typing import Any

TELEGRAM = "@telegram"  # "instancia" de los chats de Telegram


class ChannelError(Exception):
    """El canal rechazó la solicitud. `status_code` decide si vale la pena reintentar."""

    def __init__(self, status_code: int, body: Any) -> None:
        super().__init__(f"{type(self).__name__} {status_code}: {body}")
        self.status_code = status_code
        self.body = body


def channel_name(instance: str) -> str:
    return "Telegram" if instance == TELEGRAM else "WhatsApp"
