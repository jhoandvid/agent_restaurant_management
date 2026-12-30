"""Claude con tu propia suscripción (`claude setup-token`), por medio del Agent SDK de Claude Code.

SOLO para pruebas tuyas. La suscripción es de uso individual: para atender clientes hay que usar AGENT=claude con una
API key. Por eso solo responde en la web abierta desde este computador (ver webchat.py) y, en WhatsApp o Telegram, a una única persona.
"""

import logging
import tempfile
from typing import Any

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, create_sdk_mcp_server, query, tool

from ..config import Settings
from .base import WEB, Reply, Turn
from .claude import MAX_STEPS, TRANSFER_TOOL, system_prompt, transfer_reply
from .order_tools import ORDER_TOOLS, customer_card, run_tool, show_tools

log = logging.getLogger(__name__)

_ROLE = {"user": "Cliente", "assistant": "Tú", "human": "Asesor humano"}


def is_owner(settings: Settings, instance: str, number: str) -> bool:
    """El único autorizado en ese canal, el de quien tiene la suscripción."""
    return settings.allowed(instance) == {number}


def sdk_options(settings: Settings, home: str, **options: Any) -> ClaudeAgentOptions:
    """Claude Code aislado: sin archivos, sin comandos y sin la configuración de este usuario."""
    return ClaudeAgentOptions(
        model=settings.agent_model,
        tools=[],
        strict_mcp_config=True,
        permission_mode="dontAsk",
        setting_sources=[],
        cwd=home,
        env={
            "CLAUDE_CODE_OAUTH_TOKEN": settings.claude_code_oauth_token,
            "ANTHROPIC_API_KEY": "",
            "HOME": home,
            "CLAUDE_CONFIG_DIR": home,
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        },
        extra_args={"no-session-persistence": None},
        **options,
    )


class PersonalAgent:
    local_only = True  # webchat.py: fuera de este computador responde el guiado

    def __init__(self, settings: Settings) -> None:
        if not settings.claude_code_oauth_token:
            raise ValueError("El agente personal necesita CLAUDE_CODE_OAUTH_TOKEN (créalo con: claude setup-token)")
        self.settings = settings
        self.system_prompt = system_prompt(settings)
        # Carpeta vacía: no lee ni toca la configuración de Claude Code de este usuario
        self._home = tempfile.TemporaryDirectory(prefix="agente-personal-")

    async def close(self) -> None:
        self._home.cleanup()

    async def reply(self, turn: Turn) -> Reply | None:
        if turn.instance != WEB and not is_owner(self.settings, turn.instance, turn.number):
            log.error("El agente personal solo te responde a ti: pon un solo valor, el tuyo, en AGENT_ALLOWED_NUMBERS o TELEGRAM_ALLOWED_IDS")
            return None
        transfer: dict[str, Any] = {}
        definitions = [*(ORDER_TOOLS if turn.desk else []), TRANSFER_TOOL, *show_tools(turn.instance)]
        options = sdk_options(
            self.settings, self._home.name,
            system_prompt=self.system_prompt,
            effort=self.settings.agent_effort,  # type: ignore[arg-type]
            max_turns=MAX_STEPS,
            # Quien chatea no puede llegar a archivos ni comandos: solo existen las herramientas de pedidos
            mcp_servers={"pedidos": create_sdk_mcp_server("pedidos", tools=[self._tool(d, turn, transfer) for d in definitions])},
            allowed_tools=[f"mcp__pedidos__{d['name']}" for d in definitions],
        )
        result: ResultMessage | None = None
        async for message in query(prompt=await _prompt(turn), options=options):
            if isinstance(message, ResultMessage):
                result = message
        if transfer:
            return transfer_reply(transfer)
        if result is None or result.is_error or not result.result:
            detail = (result.subtype, result.api_error_status, result.errors or result.result) if result else "sin respuesta"
            raise RuntimeError(f"Claude Code no respondió: {detail}")
        return Reply(text=await turn.desk.with_total(result.result.strip()) if turn.desk else result.result.strip())

    @staticmethod
    def _tool(definition: dict[str, Any], turn: Turn, transfer: dict[str, Any]) -> Any:
        name = definition["name"]

        @tool(name, definition["description"], definition["input_schema"])
        async def run(data: dict[str, Any]) -> dict[str, Any]:
            content, failed = "Hecho", False
            if name == TRANSFER_TOOL["name"]:
                transfer.update(data)
            elif turn.desk:
                content, failed = await run_tool(turn.desk, name, data)
            return {"content": [{"type": "text", "text": content}], "is_error": failed}

        return run


async def _prompt(turn: Turn) -> str:
    """El SDK recibe un solo mensaje: la conversación previa va escrita."""
    past = "\n".join(f"{_ROLE[h.role]}: {h.content}" for h in turn.history)
    card = await customer_card(turn.desk) if turn.desk else ""
    before = f"[Conversación hasta ahora]\n{past}\n\n" if past else ""
    return f"{before}{card}[Mensaje nuevo del cliente; responde solo a este]\n{turn.text}"
