"""Cliente asíncrono genérico para Evolution API v2."""

from typing import Any

import httpx


class EvolutionError(Exception):
    def __init__(self, status_code: int, body: Any):
        super().__init__(f"Evolution API error {status_code}: {body}")
        self.status_code = status_code
        self.body = body


class EvolutionClient:
    def __init__(self, base_url: str, api_key: str, instance: str, timeout: float = 30.0):
        self.instance = instance
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"apikey": api_key, "Content-Type": "application/json"},
            timeout=timeout,
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> "EvolutionClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Llamada cruda a cualquier endpoint, por si falta un helper."""
        resp = await self._http.request(method, path, **kwargs)
        try:
            body = resp.json()
        except ValueError:
            body = resp.text
        if resp.is_error:
            raise EvolutionError(resp.status_code, body)
        return body

    def _i(self, instance: str | None) -> str:
        return instance or self.instance

    # ---------------- Instancias ----------------
    async def create_instance(
        self,
        instance: str | None = None,
        *,
        webhook_url: str | None = None,
        events: list[str] | None = None,
        **extra: Any,
    ) -> Any:
        payload: dict[str, Any] = {
            "instanceName": self._i(instance),
            "qrcode": True,
            "integration": "WHATSAPP-BAILEYS",
            **extra,
        }
        if webhook_url:
            payload["webhook"] = {
                "url": webhook_url,
                "byEvents": False,
                "base64": False,
                "events": events or ["MESSAGES_UPSERT", "CONNECTION_UPDATE", "QRCODE_UPDATED"],
            }
        return await self.request("POST", "/instance/create", json=payload)

    async def fetch_instances(self) -> Any:
        return await self.request("GET", "/instance/fetchInstances")

    async def connect(self, instance: str | None = None) -> Any:
        """Devuelve el QR (`base64`) y el `pairingCode`/`code` para vincular."""
        return await self.request("GET", f"/instance/connect/{self._i(instance)}")

    async def connection_state(self, instance: str | None = None) -> Any:
        return await self.request("GET", f"/instance/connectionState/{self._i(instance)}")

    async def logout(self, instance: str | None = None) -> Any:
        return await self.request("DELETE", f"/instance/logout/{self._i(instance)}")

    async def delete_instance(self, instance: str | None = None) -> Any:
        return await self.request("DELETE", f"/instance/delete/{self._i(instance)}")

    async def set_webhook(
        self,
        url: str,
        events: list[str] | None = None,
        instance: str | None = None,
        *,
        enabled: bool = True,
    ) -> Any:
        payload = {
            "webhook": {
                "enabled": enabled,
                "url": url,
                "webhookByEvents": False,
                "webhookBase64": False,
                "events": events or ["MESSAGES_UPSERT", "CONNECTION_UPDATE", "QRCODE_UPDATED"],
            }
        }
        return await self.request("POST", f"/webhook/set/{self._i(instance)}", json=payload)

    # ---------------- Mensajes ----------------
    async def send_text(
        self, number: str, text: str, instance: str | None = None, *, delay: int = 0, quoted_id: str | None = None
    ) -> Any:
        payload: dict[str, Any] = {"number": number, "text": text}
        if delay:
            payload["delay"] = delay
        if quoted_id:
            payload["quoted"] = {"key": {"id": quoted_id}}
        return await self.request("POST", f"/message/sendText/{self._i(instance)}", json=payload)

    async def send_media(
        self,
        number: str,
        media: str,
        mediatype: str = "image",
        *,
        mimetype: str | None = None,
        caption: str = "",
        file_name: str | None = None,
        instance: str | None = None,
    ) -> Any:
        """`media` puede ser URL o base64. `mediatype`: image | video | document."""
        payload: dict[str, Any] = {"number": number, "mediatype": mediatype, "media": media, "caption": caption}
        if mimetype:
            payload["mimetype"] = mimetype
        if file_name:
            payload["fileName"] = file_name
        return await self.request("POST", f"/message/sendMedia/{self._i(instance)}", json=payload)

    async def send_audio(self, number: str, audio: str, instance: str | None = None) -> Any:
        return await self.request(
            "POST", f"/message/sendWhatsAppAudio/{self._i(instance)}", json={"number": number, "audio": audio}
        )

    async def send_presence(
        self, number: str, presence: str = "composing", delay: int = 1200, instance: str | None = None
    ) -> Any:
        """presence: composing | recording | paused | available | unavailable."""
        return await self.request(
            "POST",
            f"/chat/sendPresence/{self._i(instance)}",
            json={"number": number, "presence": presence, "delay": delay},
        )

    async def mark_as_read(self, remote_jid: str, message_id: str, instance: str | None = None) -> Any:
        payload = {"readMessages": [{"remoteJid": remote_jid, "fromMe": False, "id": message_id}]}
        return await self.request("POST", f"/chat/markMessageAsRead/{self._i(instance)}", json=payload)

    async def get_media_base64(self, message_id: str, instance: str | None = None) -> Any:
        """Descarga un adjunto recibido (imagen, audio, documento) en base64."""
        return await self.request(
            "POST",
            f"/chat/getBase64FromMediaMessage/{self._i(instance)}",
            json={"message": {"key": {"id": message_id}}},
        )

    async def find_messages(self, remote_jid: str, instance: str | None = None, limit: int = 50) -> Any:
        payload = {"where": {"key": {"remoteJid": remote_jid}}, "limit": limit}
        return await self.request("POST", f"/chat/findMessages/{self._i(instance)}", json=payload)

    # ---------------- Chatwoot ----------------
    async def set_chatwoot(
        self,
        url: str,
        account_id: str,
        token: str,
        inbox_name: str = "WhatsApp",
        instance: str | None = None,
        **extra: Any,
    ) -> Any:
        """Activa la integración nativa Evolution <-> Chatwoot (crea el inbox automáticamente)."""
        payload: dict[str, Any] = {
            "enabled": True,
            "url": url,
            "accountId": str(account_id),
            "token": token,
            "nameInbox": inbox_name,
            "signMsg": False,
            "reopenConversation": True,
            "conversationPending": False,
            "mergeBrazilContacts": False,
            "importContacts": False,
            "importMessages": False,
            "daysLimitImportMessages": 0,
            "autoCreate": True,
            "ignoreJids": ["@g.us", "@broadcast"],
            **extra,
        }
        return await self.request("POST", f"/chatwoot/set/{self._i(instance)}", json=payload)

    async def find_chatwoot(self, instance: str | None = None) -> Any:
        return await self.request("GET", f"/chatwoot/find/{self._i(instance)}")
