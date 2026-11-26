"""Agente con Claude (Messages API). Requiere ANTHROPIC_API_KEY."""

import logging
from pathlib import Path
from typing import Any

import anthropic

from ..config import Settings
from .base import HistoryItem, Reply, Turn

log = logging.getLogger(__name__)

DEFAULT_SYSTEM_PROMPT = (
    "Eres un asistente de atención al cliente por WhatsApp. Responde en el idioma del cliente, "
    "con mensajes breves y claros, sin markdown (WhatsApp solo admite *negrita* y _cursiva_). "
    "Si no sabes algo, dilo; no inventes datos. Si el cliente pide hablar con una persona, está "
    "molesto, o la consulta requiere a un humano (pagos, reclamos, datos de cuenta), usa la "
    "herramienta transfer_to_human."
)

TRANSFER_TOOL: dict[str, Any] = {
    "name": "transfer_to_human",
    "description": (
        "Transfiere la conversación a un asesor humano y deja de responder en este chat. "
        "Úsala cuando el cliente pida una persona, esté molesto, o la consulta esté fuera de tu alcance."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "reason": {"type": "string", "description": "Motivo breve, visible para el asesor."},
            "message_to_customer": {
                "type": "string",
                "description": "Mensaje corto para el cliente avisando del traspaso.",
            },
        },
        "required": ["reason", "message_to_customer"],
        "additionalProperties": False,
    },
    "strict": True,
}


class ClaudeAgent:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = anthropic.AsyncAnthropic()
        path = Path(settings.agent_system_prompt_file)
        self.system_prompt = path.read_text(encoding="utf-8").strip() if path.is_file() else DEFAULT_SYSTEM_PROMPT

    async def reply(self, turn: Turn) -> Reply | None:
        messages = build_messages(turn)
        response = await self.client.beta.messages.create(
            model=self.settings.agent_model,
            max_tokens=self.settings.agent_max_tokens,
            system=self.system_prompt,
            messages=messages,
            tools=[TRANSFER_TOOL],
            tool_choice={"type": "auto"},
            output_config={"effort": self.settings.agent_effort},
            cache_control={"type": "ephemeral"},
            # Si el modelo rechaza la solicitud, la API reintenta con el modelo de respaldo recomendado
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )

        if response.stop_reason == "refusal":
            log.warning("Claude rechazó la solicitud (%s): traspaso a humano", response.stop_details)
            return Reply(handoff=True, handoff_reason="El modelo no pudo atender la solicitud")

        text = "\n".join(b.text for b in response.content if b.type == "text").strip() or None
        for block in response.content:
            if block.type == "tool_use" and block.name == "transfer_to_human":
                data = block.input if isinstance(block.input, dict) else {}
                return Reply(
                    text=data.get("message_to_customer") or text,
                    handoff=True,
                    handoff_reason=data.get("reason"),
                )
        if response.stop_reason == "max_tokens":
            log.warning("Respuesta truncada por max_tokens (AGENT_MAX_TOKENS=%s)", self.settings.agent_max_tokens)
        if not text:
            log.warning("Claude no devolvió texto: se envía el mensaje genérico")
            text = self.settings.agent_generic_message
        return Reply(text=text)


def build_messages(turn: Turn) -> list[dict[str, Any]]:
    """Historial + mensajes nuevos en formato Messages API (debe empezar por 'user')."""
    msgs: list[dict[str, Any]] = [_to_param(h) for h in turn.history]
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    header = f"[Cliente: {turn.contact_name or 'sin nombre'} | +{turn.number}]\n" if not msgs else ""
    msgs.append({"role": "user", "content": header + turn.text})
    return msgs


def _to_param(item: HistoryItem) -> dict[str, Any]:
    if item.role == "human":
        return {"role": "assistant", "content": f"[Respuesta de un asesor humano] {item.content}"}
    return {"role": item.role, "content": item.content}
