"""Panel: /api/admin/evals (header X-API-Key)."""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ..agents import Agent
from ..shop.session import is_local
from .runner import Channel, Evaluations, Run
from .scenarios import BY_ID, SCENARIOS

AGENTS = {
    "GuidedAgent": "guiado, sin IA", "ClaudeAgent": "Claude", "PersonalAgent": "Claude, tu suscripción",
    "GenericAgent": "mensaje fijo", "EchoAgent": "eco",
}


class ScenarioOut(BaseModel):
    id: str
    name: str
    about: str


class ChannelOut(BaseModel):
    id: Channel
    agent: str


class RunRow(BaseModel):
    """Resumen para el historial."""

    id: str
    channel: Channel
    agent: str
    created_at: Any
    status: str
    passed: int
    judged: int
    total: int
    average: float | None


class EvalsOut(BaseModel):
    problem: str  # por qué no se puede evaluar; vacío si se puede
    running: str | None
    channels: list[ChannelOut]
    scenarios: list[ScenarioOut]
    runs: list[RunRow]


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: Channel
    scenarios: Annotated[list[str], Field(min_length=1, max_length=len(SCENARIOS))]


def _row(run: Run) -> RunRow:
    verdicts = [r.verdict for r in run.results if r.verdict]
    return RunRow(
        **run.model_dump(include={"id", "channel", "created_at", "status"}), agent=AGENTS.get(run.agent, run.agent),
        passed=sum(v.passed for v in verdicts), judged=len(verdicts), total=len(run.results),
        average=round(sum(v.average for v in verdicts) / len(verdicts), 1) if verdicts else None,
    )


def create_evals_router(require_api_key: Callable[..., None], evals: Evaluations) -> APIRouter:
    router = APIRouter(prefix="/api/admin/evals", dependencies=[Depends(require_api_key)])

    def agents(request: Request) -> dict[Channel, Agent]:
        web = getattr(request.app.state, "web_chat", None)
        ctx = request.app.state.ctx
        chat: Channel = "telegram" if ctx.telegram else "whatsapp"  # el agente es el mismo en los dos
        found: dict[Channel, Agent | None] = {chat: ctx.agent, "web": web.agent if web else None}
        return {k: a for k, a in found.items() if a is not None}

    def problem(request: Request) -> str:
        s = request.app.state.ctx.settings
        if not s.anthropic_api_key and not s.claude_code_oauth_token:
            return "El cliente simulado y el juez usan Claude: falta ANTHROPIC_API_KEY (o CLAUDE_CODE_OAUTH_TOKEN) en .env."
        if not s.anthropic_api_key and not is_local(request):
            return "Con tu suscripción de Claude solo se puede evaluar abriendo el panel en localhost."
        return "" if agents(request) else "No hay ningún agente activo para evaluar."

    @router.get("")
    async def overview(request: Request) -> EvalsOut:
        return EvalsOut(
            problem=problem(request), running=evals.current.id if evals.running and evals.current else None,
            channels=[ChannelOut(id=k, agent=AGENTS.get(type(a).__name__, type(a).__name__)) for k, a in agents(request).items()],
            scenarios=[ScenarioOut(**s.model_dump(include={"id", "name", "about"})) for s in SCENARIOS],
            runs=[_row(r) for r in await evals.list(request.app.state.ctx)],
        )

    @router.post("", status_code=202)
    async def start(body: StartIn, request: Request) -> Run:
        ctx = request.app.state.ctx
        if why := problem(request):
            raise HTTPException(status_code=409, detail=why)
        if evals.running:
            raise HTTPException(status_code=409, detail="Ya hay una evaluación en curso.")
        agent = agents(request).get(body.channel)
        if agent is None:
            raise HTTPException(status_code=409, detail="Ese canal no tiene un agente activo.")
        if unknown := set(body.scenarios) - BY_ID.keys():
            raise HTTPException(status_code=422, detail=f"No existe el cliente {', '.join(sorted(unknown))}.")
        llm = evals.load_llm(ctx.settings)
        if llm is None:
            raise HTTPException(status_code=409, detail="No hay un modelo configurado para evaluar.")
        return await evals.start(ctx, agent, body.channel, [BY_ID[i] for i in dict.fromkeys(body.scenarios)], llm)

    @router.post("/stop", status_code=204)
    async def stop() -> None:
        await evals.stop()

    @router.get("/{run_id}")
    async def detail(run_id: str, request: Request) -> Run:
        run = await evals.get(request.app.state.ctx, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="No existe esta evaluación")
        return run

    return router
