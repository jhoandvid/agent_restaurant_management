"""Preguntas sueltas a Claude con respuesta en JSON, con API key o con la suscripción de quien prueba."""

import asyncio
import json
import tempfile
from typing import Any, Literal, Protocol

import anthropic
from claude_agent_sdk import ResultMessage, query

from .agents.personal import sdk_options
from .config import Settings

Effort = Literal["low", "medium"]
TIMEOUT = 120  # segundos


class LLM(Protocol):
    mode: Literal["api", "personal"]

    async def ask(self, system: str, prompt: str, schema: dict[str, Any], effort: Effort) -> dict[str, Any]: ...
    async def close(self) -> None: ...


class ApiLLM:
    mode: Literal["api", "personal"] = "api"

    def __init__(self, settings: Settings) -> None:
        self.model = settings.agent_model
        self.client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key, timeout=TIMEOUT, max_retries=2)

    async def close(self) -> None:
        await self.client.close()

    async def ask(self, system: str, prompt: str, schema: dict[str, Any], effort: Effort) -> dict[str, Any]:
        response = await self.client.beta.messages.create(
            model=self.model, max_tokens=8192, system=system, messages=[{"role": "user", "content": prompt}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        )
        if response.stop_reason != "end_turn":
            raise RuntimeError(f"Claude no terminó la respuesta: {response.stop_reason}")
        return json.loads("".join(b.text for b in response.content if b.type == "text"))


class PersonalLLM:
    """Con la suscripción (claude setup-token). Solo para pruebas de su dueño, desde su computador."""

    mode: Literal["api", "personal"] = "personal"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._home = tempfile.TemporaryDirectory(prefix="evaluador-")

    async def close(self) -> None:
        self._home.cleanup()

    async def ask(self, system: str, prompt: str, schema: dict[str, Any], effort: Effort) -> dict[str, Any]:
        options = sdk_options(
            self.settings, self._home.name, system_prompt=system, effort=effort, max_turns=4,
            output_format={"type": "json_schema", "schema": schema},
        )
        result: ResultMessage | None = None
        async with asyncio.timeout(TIMEOUT):
            async for message in query(prompt=prompt, options=options):
                if isinstance(message, ResultMessage):
                    result = message
        if result is None or result.is_error or not isinstance(result.structured_output, dict):
            raise RuntimeError(f"Claude Code no respondió: {result.subtype if result else 'sin respuesta'}")
        return result.structured_output


def load_llm(settings: Settings) -> LLM | None:
    if settings.anthropic_api_key:
        return ApiLLM(settings)
    return PersonalLLM(settings) if settings.claude_code_oauth_token else None
