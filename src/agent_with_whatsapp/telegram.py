"""Canal de Telegram (Bot API) por sondeo: la app pregunta por mensajes nuevos, así que no necesita una URL pública.

El cliente tiene los mismos métodos de envío que EvolutionClient; `Context.channel` elige cuál usar.
"""

import asyncio
import base64
import json
import logging
import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import httpx

from .channels import TELEGRAM, ChannelError
from .evolution.schemas import IncomingMessage

if TYPE_CHECKING:
    from .handlers import Context

log = logging.getLogger(__name__)

MAX_TEXT, MAX_CAPTION = 4096, 1024  # límites de Telegram
POLL = 25  # segundos que Telegram espera antes de contestar que no hay nada
COMMANDS = {
    "start": ("Empezar", "hola"),
    "carta": ("Ver la carta", "ver carta"),
    "pedidos": ("Ver mis pedidos", "mis pedidos"),
    "asesor": ("Hablar con una persona", "quiero hablar con un asesor"),
}
# Mismos nombres que WhatsApp, para que el historial, los comprobantes y el panel los traten igual
_MEDIA = {
    "photo": "imageMessage", "document": "documentMessage", "voice": "audioMessage", "audio": "audioMessage",
    "video": "videoMessage", "video_note": "videoMessage", "sticker": "stickerMessage",
}


class TelegramError(ChannelError):
    pass


def chat_number(chat_id: str) -> str:
    return chat_id.split("@")[0]


def file_of(message_id: str | None) -> str | None:
    """El id guardado es chat:mensaje[:archivo]: así se puede descargar un adjunto más tarde."""
    parts = (message_id or "").split(":", 2)
    return parts[2] if len(parts) == 3 else None


class TelegramClient:
    def __init__(self, token: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.username = ""
        self.problem = ""  # por qué no está recibiendo mensajes; se muestra en el panel
        self._token = token  # va en la URL: nunca registrar las URL
        self._http = httpx.AsyncClient(base_url="https://api.telegram.org", timeout=POLL + 15, transport=transport)

    async def close(self) -> None:
        await self._http.aclose()

    async def call(self, method: str, data: dict[str, Any] | None = None, files: dict[str, Any] | None = None) -> Any:
        path = f"/bot{self._token}/{method}"
        response = await (self._http.post(path, data=data, files=files) if files else self._http.post(path, json=data or {}))
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not body.get("ok"):
            raise TelegramError(body.get("error_code") or response.status_code, body.get("description") or "sin detalle")
        return body["result"]

    async def connect(self) -> None:
        self.username = (await self.call("getMe"))["username"]
        await self.call("deleteWebhook")  # con un webhook puesto, Telegram no permite el sondeo
        await self.call("setMyCommands", {"commands": [{"command": c, "description": d} for c, (d, _) in COMMANDS.items()]})

    # ---------------- Mismos métodos que EvolutionClient ----------------
    async def send_text(
        self, number: str, text: str, instance: str | None = None, *, delay: int = 0, options: list[str] | None = None
    ) -> dict[str, Any]:
        chunks = split_text(text)
        for i, chunk in enumerate(chunks):
            sent = await self.call("sendMessage", {
                "chat_id": chat_number(number), "text": chunk, "link_preview_options": {"is_disabled": True},
                "reply_markup": keyboard(options if i == len(chunks) - 1 else None),
            })
        return _sent(sent)

    async def send_media(
        self, number: str, media: str, mediatype: str = "document", *, mimetype: str | None = None, caption: str = "",
        file_name: str | None = None, instance: str | None = None, options: list[str] | None = None,
    ) -> dict[str, Any]:
        """`media` en base64. Un texto que no cabe como pie va en un mensaje aparte."""
        fits = len(caption) <= MAX_CAPTION
        data: dict[str, Any] = {"chat_id": chat_number(number)}
        if fits:
            data |= {"caption": caption, "reply_markup": json.dumps(keyboard(options))}
        file = (file_name or "archivo", base64.b64decode(media), mimetype or "application/octet-stream")
        sent = _sent(await self.call("sendDocument", data, {"document": file}))
        return sent if fits else await self.send_text(number, caption, options=options)

    async def send_presence(
        self, number: str, presence: str = "composing", delay: int = 0, instance: str | None = None
    ) -> None:
        await self.call("sendChatAction", {"chat_id": chat_number(number), "action": "typing"})

    async def mark_as_read(self, remote_jid: str, message_id: str, instance: str | None = None) -> None:
        """Los bots de Telegram no marcan mensajes como leídos."""

    async def get_media_base64(self, message_id: str, instance: str | None = None) -> dict[str, str]:
        return {"base64": base64.b64encode(await self.download(message_id)).decode()}

    async def download(self, message_id: str) -> bytes:
        file_id = file_of(message_id)
        if file_id is None:
            raise TelegramError(404, "El mensaje no tiene archivo")
        path = (await self.call("getFile", {"file_id": file_id}))["file_path"]
        response = await self._http.get(f"/file/bot{self._token}/{path}")
        if response.is_error:
            raise TelegramError(response.status_code, "No se pudo descargar el archivo")
        return response.content


def keyboard(options: list[str] | None) -> dict[str, Any]:
    """Los botones escriben su texto en el chat. Sin opciones se quitan los del mensaje anterior."""
    if not options:
        return {"remove_keyboard": True}
    rows = [[{"text": o} for o in options[i : i + 2]] for i in range(0, len(options), 2)]
    return {"keyboard": rows, "resize_keyboard": True, "one_time_keyboard": True}


def split_text(text: str) -> list[str]:
    chunks = []
    while len(text) > MAX_TEXT:
        cut = text.rfind("\n", 1, MAX_TEXT)
        cut = cut if cut > 0 else MAX_TEXT
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return [*chunks, text]


def _sent(message: dict[str, Any]) -> dict[str, Any]:
    return {"key": {"id": f"{message['chat']['id']}:{message['message_id']}"}}


def parse(update: dict[str, Any]) -> IncomingMessage | None:
    """None si no es un mensaje de una persona en un chat privado."""
    m = update.get("message") or {}
    chat, sender = m.get("chat") or {}, m.get("from") or {}
    if chat.get("type") != "private" or sender.get("is_bot"):
        return None
    text = m.get("text") or m.get("caption")
    if text and (command := re.match(r"/(\w+)", text)) and command[1].lower() in COMMANDS:
        text = COMMANDS[command[1].lower()][1]
    contact = m.get("contact") or {}
    if contact.get("user_id") == sender.get("id") and contact.get("phone_number"):  # compartió su propio número
        text = contact["phone_number"].lstrip("+")
    media = next((k for k in _MEDIA if m.get(k)), None)
    file = m[media][-1] if media == "photo" else m[media] if media else {}  # las fotos vienen en varios tamaños
    kind = _MEDIA[media] if media else "locationMessage" if m.get("location") else "contactMessage" if contact else "conversation"
    if not text and kind == "conversation":
        return None  # avisos de Telegram, encuestas…
    message_id = f"{chat['id']}:{m['message_id']}"
    return IncomingMessage(
        instance=TELEGRAM, message_id=f"{message_id}:{file['file_id']}" if file else message_id,
        remote_jid=f"{chat['id']}@telegram", number=str(sender.get("id", chat["id"])), from_me=False, is_group=False,
        push_name=" ".join(filter(None, (sender.get("first_name"), sender.get("last_name")))) or None,
        message_type=kind, text=text, has_media=bool(media), timestamp=datetime.fromtimestamp(m["date"], UTC),
    )


async def poll(ctx: "Context", client: TelegramClient) -> None:
    """Recibe mensajes hasta que se cancele la tarea. Solo puede haber una app usando el mismo token."""
    from .handlers import receive  # aquí: handlers importa este módulo

    offset, wait = 0, 1
    while True:
        try:
            if not client.username:
                await client.connect()
                log.info("Telegram conectado: https://t.me/%s", client.username)
            updates = await client.call("getUpdates", {"offset": offset, "timeout": POLL, "allowed_updates": ["message"]})
            client.problem, wait = "", 1
        except TelegramError as exc:
            if exc.status_code in (401, 404):
                client.problem = "Telegram no reconoce el token. Revisa TELEGRAM_BOT_TOKEN en .env."
                log.error(client.problem)
                return
            client.problem = (
                "Otra aplicación está usando el mismo bot de Telegram." if exc.status_code == 409
                else f"Telegram respondió un error ({exc.status_code})."
            )
            log.warning("%s %s", client.problem, exc.body)
        except httpx.HTTPError as exc:
            client.problem = "No hay conexión con Telegram."
            log.warning("%s %s", client.problem, type(exc).__name__)
        if client.problem:
            await asyncio.sleep(wait)
            wait = min(wait * 2, 60)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            try:
                if msg := parse(update):
                    await receive(msg, ctx)
            except Exception:  # un mensaje raro no puede detener el canal
                log.exception("No se pudo procesar un mensaje de Telegram")
