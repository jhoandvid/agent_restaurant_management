"""Cliente mínimo de la API de Chatwoot para el traspaso bot <-> humano."""

import logging
import re
from typing import Any

import httpx

log = logging.getLogger(__name__)


class ChatwootClient:
    def __init__(self, base_url: str, account_id: str, token: str, timeout: float = 15.0) -> None:
        self.account = account_id
        self._http = httpx.AsyncClient(
            base_url=f"{base_url.rstrip('/')}/api/v1/accounts/{account_id}",
            headers={"api_access_token": token},
            timeout=timeout,
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def _req(self, method: str, path: str, **kw: Any) -> Any:
        r = await self._http.request(method, path, **kw)
        r.raise_for_status()
        return r.json() if r.content else None

    async def find_conversation(self, number: str) -> dict[str, Any] | None:
        """Última conversación no resuelta del contacto con ese número."""
        found = await self._req("GET", "/contacts/search", params={"q": number})
        for contact in (found or {}).get("payload", []):
            convs = await self._req("GET", f"/contacts/{contact['id']}/conversations")
            items = sorted((convs or {}).get("payload", []), key=lambda c: c["id"], reverse=True)
            for conv in items:
                if conv.get("status") != "resolved":
                    return conv
            if items:
                return items[0]
        return None

    async def escalate(self, number: str, reason: str, label: str) -> bool:
        """Marca la conversación para un humano: etiqueta, nota privada y estado 'open'."""
        conv = await self.find_conversation(number)
        if not conv:
            log.warning("Chatwoot: no encontré conversación para %s", number)
            return False
        cid = conv["id"]
        labels = set(conv.get("labels") or []) | {label}
        await self._req("POST", f"/conversations/{cid}/labels", json={"labels": sorted(labels)})
        await self._req(
            "POST", f"/conversations/{cid}/messages",
            json={"content": f"🤖 El bot transfirió la conversación. Motivo: {reason}", "private": True},
        )
        await self._req("POST", f"/conversations/{cid}/toggle_status", json={"status": "open"})
        return True

    async def ensure_webhook(self, url: str, subscriptions: list[str]) -> None:
        """Registra (una vez) el webhook de cuenta que avisa a la app cuando se resuelve una conversación."""
        base = url.split("?")[0]
        hooks = await self._req("GET", "/webhooks")
        for h in (hooks or {}).get("payload", {}).get("webhooks", []):
            if str(h.get("url", "")).split("?")[0] == base:
                if h.get("url") != url or sorted(h.get("subscriptions") or []) != sorted(subscriptions):
                    await self._req("PATCH", f"/webhooks/{h['id']}", json={"url": url, "subscriptions": subscriptions})
                return
        await self._req("POST", "/webhooks", json={"url": url, "subscriptions": subscriptions})
        log.info("Chatwoot: webhook de cuenta registrado (%s)", base)


def chat_ids_from_chatwoot(payload: dict[str, Any]) -> list[str]:
    """Posibles remoteJid del contacto de un evento de Chatwoot."""
    sender = ((payload.get("meta") or {}).get("sender")) or {}
    ids: list[str] = []
    if ident := sender.get("identifier"):
        ids.append(str(ident))
    if phone := sender.get("phone_number"):
        digits = re.sub(r"\D", "", str(phone))
        if digits:
            ids.append(f"{digits}@s.whatsapp.net")
    return list(dict.fromkeys(ids))
