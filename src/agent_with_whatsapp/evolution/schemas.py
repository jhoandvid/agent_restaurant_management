"""Modelos del webhook de Evolution API y normalización a un mensaje genérico."""

import re
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..channels import TELEGRAM


class WebhookEvent(BaseModel):
    """Envoltorio que Evolution envía en cada webhook."""

    model_config = ConfigDict(extra="allow")

    event: str  # p.ej. "messages.upsert", "connection.update"
    instance: str
    data: Any = None
    sender: str | None = None
    server_url: str | None = None
    date_time: str | None = None
    apikey: str | None = None

    @property
    def normalized_event(self) -> str:
        """`messages.upsert` / `MESSAGES_UPSERT` / `messages-upsert` -> `messages.upsert`."""
        return self.event.lower().replace("_", ".").replace("-", ".")


class IncomingMessage(BaseModel):
    """Mensaje entrante normalizado, independiente del formato de Evolution."""

    instance: str
    message_id: str
    remote_jid: str  # chat (persona o grupo)
    number: str  # número del remitente sin sufijo, usable en send_text
    from_me: bool
    is_group: bool
    participant: str | None = None  # remitente real dentro de un grupo
    push_name: str | None = None
    message_type: str
    text: str | None = None
    has_media: bool = False
    stored: bool = False  # ya está en el historial: el bot lo retoma porque el equipo no respondió (ver resume.py)
    timestamp: datetime
    raw: dict[str, Any] = Field(default_factory=dict, repr=False)  # no se guarda en la cola

    @property
    def phone(self) -> str | None:
        """Teléfono real del cliente. WhatsApp a veces solo da un id interno (LID), que no es un teléfono. Telegram nunca lo da."""
        if self.is_group or self.instance == TELEGRAM or self.remote_jid == f"{self.number}@lid":
            return None
        number = self.number.split(":")[0]  # "57300…:12" = dispositivo vinculado
        return number if re.fullmatch(r"[0-9]{7,15}", number) else None

    @classmethod
    def from_web(cls, instance: str, chat_id: str, text: str) -> "IncomingMessage":
        return cls(
            instance=instance, message_id="", remote_jid=chat_id, number="", from_me=False, is_group=False,
            message_type="conversation", text=text, timestamp=datetime.now(tz=timezone.utc),
        )

    @classmethod
    def from_event(cls, event: WebhookEvent) -> "IncomingMessage | None":
        data = event.data
        if isinstance(data, list):  # algunas versiones envían lista
            data = data[0] if data else None
        if not isinstance(data, dict) or "key" not in data:
            return None

        key: dict[str, Any] = data["key"]
        message: dict[str, Any] = data.get("message") or {}
        remote_jid: str = key.get("remoteJid", "")
        is_group = remote_jid.endswith("@g.us")

        # Con LID (@lid) el número real viene en remoteJidAlt / senderPn
        jid_for_number = remote_jid
        if remote_jid.endswith("@lid"):
            jid_for_number = key.get("remoteJidAlt") or key.get("senderPn") or remote_jid

        message_type = data.get("messageType") or next(iter(message), "unknown")
        ts = data.get("messageTimestamp")
        timestamp = (
            datetime.fromtimestamp(int(ts), tz=timezone.utc) if ts else datetime.now(tz=timezone.utc)
        )

        return cls(
            instance=event.instance,
            message_id=key.get("id", ""),
            remote_jid=remote_jid,
            number=jid_for_number.split("@")[0],
            from_me=bool(key.get("fromMe")),
            is_group=is_group,
            participant=key.get("participant") or key.get("participantAlt"),
            push_name=data.get("pushName"),
            message_type=message_type,
            text=extract_text(message),
            has_media=any(k in message for k in _MEDIA_KEYS),
            timestamp=timestamp,
            raw=data,
        )


_MEDIA_KEYS = ("imageMessage", "videoMessage", "audioMessage", "documentMessage", "stickerMessage")


def extract_text(message: dict[str, Any]) -> str | None:
    if not message:
        return None
    # WhatsApp envuelve los documentos que llevan texto
    if wrapped := (message.get("documentWithCaptionMessage") or {}).get("message"):
        return extract_text(wrapped)
    if text := message.get("conversation"):
        return text
    if ext := message.get("extendedTextMessage"):
        return ext.get("text")
    for k in ("imageMessage", "videoMessage", "documentMessage"):
        if caption := (message.get(k) or {}).get("caption"):
            return caption
    if btn := message.get("buttonsResponseMessage"):
        return btn.get("selectedDisplayText") or btn.get("selectedButtonId")
    if lst := message.get("listResponseMessage"):
        return lst.get("title") or (lst.get("singleSelectReply") or {}).get("selectedRowId")
    if tpl := message.get("templateButtonReplyMessage"):
        return tpl.get("selectedDisplayText")
    return None
