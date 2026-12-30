"""Agente con Claude (Messages API). Requiere ANTHROPIC_API_KEY."""

import logging
from pathlib import Path
from typing import Any

import anthropic

from ..config import Settings
from .base import WEB, HistoryItem, Reply, Turn
from .order_tools import ORDER_GUIDE, ORDER_TOOLS, SHOW_TOOL, customer_card, run_tool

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
        "Úsala cuando el cliente pida una persona, tenga una queja o reclamo, quiera cancelar o cambiar un pedido que ya "
        "entró a cocina, o la consulta esté fuera de tu alcance."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "kind": {
                "type": "string", "enum": ["cancelacion", "cambio", "reclamo", "humano"],
                "description": "humano = pide una persona o cualquier otro motivo.",
            },
            "order_number": {"type": "integer", "description": "Pedido del que se trata, o 0 si no es de uno."},
            "reason": {"type": "string", "description": "Motivo breve, visible para el asesor."},
            "message_to_customer": {
                "type": "string",
                "description": "Mensaje corto para el cliente avisando del traspaso.",
            },
        },
        "required": ["kind", "order_number", "reason", "message_to_customer"],
        "additionalProperties": False,
    },
    "strict": True,
}

MAX_STEPS = 10  # llamadas al modelo por turno


def system_prompt(settings: Settings) -> str:
    path = Path(settings.agent_system_prompt_file)
    prompt = path.read_text(encoding="utf-8").strip() if path.is_file() else DEFAULT_SYSTEM_PROMPT
    return f"Restaurante: {settings.restaurant_name}\n\n{prompt}\n\n{ORDER_GUIDE}"


class ClaudeAgent:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key or None)
        self.system_prompt = system_prompt(settings)

    async def close(self) -> None:
        await self.client.close()

    async def reply(self, turn: Turn) -> Reply | None:
        desk = turn.desk
        messages = build_messages(turn, await customer_card(desk) if desk else "")
        tools = [*(ORDER_TOOLS if desk else []), TRANSFER_TOOL, *([SHOW_TOOL] if turn.instance == WEB else [])]
        text: str | None = None
        for _ in range(MAX_STEPS):
            response = await self.client.beta.messages.create(
                model=self.settings.agent_model,
                max_tokens=self.settings.agent_max_tokens,
                system=self.system_prompt,
                messages=messages,
                tools=tools,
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

            text = "\n".join(b.text for b in response.content if b.type == "text").strip() or text
            if response.stop_reason != "tool_use":
                break

            results: list[dict[str, Any]] = []
            transfer: dict[str, Any] | None = None
            for block in response.content:
                if block.type != "tool_use":
                    continue
                data = block.input if isinstance(block.input, dict) else {}
                content, failed = "Hecho", False
                if block.name == "transfer_to_human":
                    transfer = data
                elif desk:
                    content, failed = await run_tool(desk, block.name, data)
                results.append(
                    {"type": "tool_result", "tool_use_id": block.id, "content": content, "is_error": failed}
                )
            if transfer is not None:
                return transfer_reply(transfer, text)
            messages += [{"role": "assistant", "content": response.content}, {"role": "user", "content": results}]

        if response.stop_reason == "max_tokens":
            log.warning("Respuesta truncada por max_tokens (AGENT_MAX_TOKENS=%s)", self.settings.agent_max_tokens)
        if not text:
            log.warning("Claude no devolvió texto: se envía el mensaje genérico")
            text = self.settings.agent_generic_message
        return Reply(text=await turn.desk.with_total(text) if turn.desk else text)


def transfer_reply(data: dict[str, Any], text: str | None = None) -> Reply:
    return Reply(
        text=data.get("message_to_customer") or text, handoff=True, handoff_reason=data.get("reason"),
        case_kind=data.get("kind"), order_number=data.get("order_number") or None,
    )


def build_messages(turn: Turn, card: str = "") -> list[dict[str, Any]]:
    """Historial + mensajes nuevos en formato Messages API (debe empezar por 'user')."""
    msgs: list[dict[str, Any]] = [_to_param(h) for h in turn.history]
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    header = f"[Cliente: {turn.contact_name or 'sin nombre'} | +{turn.number}]\n" if not msgs and turn.number else ""
    msgs.append({"role": "user", "content": header + card + turn.text})
    return msgs


def _to_param(item: HistoryItem) -> dict[str, Any]:
    if item.role == "human":
        return {"role": "assistant", "content": f"[Respuesta de un asesor humano] {item.content}"}
    return {"role": item.role, "content": item.content}
