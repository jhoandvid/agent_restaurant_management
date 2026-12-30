"""Evaluación del bot con un cliente y un juez falsos: sin red ni modelo."""

import asyncio

import pytest

from agent_with_whatsapp.app import evaluations
from agent_with_whatsapp.evals.runner import CRITERIA, verdict
from agent_with_whatsapp.evals.scenarios import SCENARIOS
from agent_with_whatsapp.shop import OrderFilter
from test_inbox import inbox  # noqa: F401
from test_shop import ADMIN

URL = "/api/admin/evals"


def judged(score=5, **low):
    return {
        "scores": {k: {"score": low.get(k, score), "reason": "x"} for k in CRITERIA}, "summary": "Bien",
        "problems": [{"quote": "a", "issue": "b", "suggestion": "c"}],
    }


class FakeLLM:
    mode = "api"

    def __init__(self, script, judge=None):
        self.script, self.judge, self.evidence, self.closed = script, judge or judged(), [], False

    async def ask(self, system, prompt, schema, effort):
        if "scores" in schema["properties"]:
            self.evidence.append(prompt)
            return self.judge
        if isinstance(self.script, Exception):
            raise self.script
        if self.script == "hang":
            await asyncio.sleep(60)
        step = prompt.count("\nTú: ")
        if step >= len(self.script):
            return {"message": "", "done": True}
        return {"message": self.script[step], "done": step == len(self.script) - 1}

    async def close(self):
        self.closed = True


@pytest.fixture
def evals(inbox, monkeypatch):  # noqa: F811
    inbox.ctx.settings.anthropic_api_key = "test"

    def use(*args, **kw):
        llm = FakeLLM(*args, **kw)
        monkeypatch.setattr(evaluations, "load_llm", lambda settings: llm)
        return llm

    inbox.use = use
    return inbox


async def start(evals, *scenarios, channel="whatsapp"):
    r = await evals.staff.post(URL, json={"channel": channel, "scenarios": scenarios or ["kevin"]}, headers=ADMIN)
    assert r.status_code == 202, r.text
    return r.json()["id"]


async def finished(evals, run_id):
    await asyncio.wait_for(evaluations._task, 5)
    return (await evals.staff.get(f"{URL}/{run_id}", headers=ADMIN)).json()


ORDER = ["2 hamburguesas y una limonada", "finalizar", "a domicilio", "Calle 10 # 5-20", "Kevin", "confirmo"]


@pytest.mark.parametrize("channel", ["whatsapp", "web"])
async def test_whole_order_without_touching_the_real_shop(evals, channel):
    llm = evals.use(ORDER[:-1] + (["3001112202"] if channel == "web" else []) + ORDER[-1:])
    run = await finished(evals, await start(evals, channel=channel))
    result = run["results"][0]
    assert (run["status"], result["status"], result["verdict"]["passed"], result["verdict"]["average"]) == ("done", "done", True, 5.0)
    assert any("Se creó el pedido #1" in line["text"] for line in result["lines"])
    assert "2 x Hamburguesa clásica" in llm.evidence[0] and "Calle 10 # 5-20" in llm.evidence[0] and llm.closed
    # Nada salió de la prueba
    assert not evals.ctx.evolution.sent and not await evals.ctx.store.chats()
    assert (await evals.ctx.shop.orders(OrderFilter())).total == 0
    page = (await evals.staff.get(URL, headers=ADMIN)).json()
    assert page["running"] is None and (page["runs"][0]["passed"], page["runs"][0]["average"]) == (1, 5.0)


async def test_telegram_takes_the_place_of_whatsapp(evals):
    evals.ctx.telegram = object()
    evals.use([*ORDER[:-1], "3001112202", "confirmo"])
    run = await finished(evals, await start(evals, channel="telegram"))
    lines = [line["text"] for line in run["results"][0]["lines"]]
    assert any("Se creó el pedido #1" in t for t in lines) and any(t.startswith("Botones: Domicilio") for t in lines)
    channels = (await evals.staff.get(URL, headers=ADMIN)).json()["channels"]
    assert [c["id"] for c in channels] == ["telegram", "web"]


async def test_handoff_ends_the_talk_and_the_late_order_exists(evals):
    llm = evals.use(["mi pedido no me ha llegado", "¿hola?"])
    run = await finished(evals, await start(evals, "rodrigo"))
    lines = run["results"][0]["lines"]
    assert [line["role"] for line in lines] == ["user", "assistant", "system"] and "reclamo" in lines[-1]["text"]
    assert '"estado": "en_camino"' in llm.evidence[0]


async def test_one_failure_does_not_stop_the_rest_and_errors_are_visible(evals):
    evals.use(RuntimeError("x"))
    run = await finished(evals, await start(evals, "kevin", "gloria"))
    assert run["status"] == "done" and [r["status"] for r in run["results"]] == ["error", "error"] and run["results"][0]["error"]


async def test_one_at_a_time_and_it_can_be_stopped(evals):
    evals.use("hang")
    run_id = await start(evals)
    r = await evals.staff.post(URL, json={"channel": "whatsapp", "scenarios": ["kevin"]}, headers=ADMIN)
    assert r.status_code == 409
    await asyncio.sleep(0)
    assert (await evals.staff.post(f"{URL}/stop", headers=ADMIN)).status_code == 204
    run = (await evals.staff.get(f"{URL}/{run_id}", headers=ADMIN)).json()
    assert run["status"] == "stopped" and run["results"][0]["status"] == "stopped" and not evaluations.running


async def test_who_can_evaluate(evals):
    assert (await evals.staff.get(URL)).status_code == 401
    assert (await evals.staff.post(URL, json={"channel": "web", "scenarios": ["nadie"]}, headers=ADMIN)).status_code == 422
    evals.ctx.settings.anthropic_api_key = ""
    evals.ctx.settings.claude_code_oauth_token = "x"  # la suscripción no se usa desde fuera de este computador
    assert "localhost" in (await evals.staff.get(URL, headers=ADMIN)).json()["problem"]
    evals.ctx.settings.claude_code_oauth_token = ""
    assert (await evals.staff.post(URL, json={"channel": "web", "scenarios": ["kevin"]}, headers=ADMIN)).status_code == 409


def test_pass_rule():
    assert verdict(judged(4)).passed and not verdict(judged(5, datos=2)).passed and not verdict(judged(3)).passed
    assert len({s.id for s in SCENARIOS}) == len(SCENARIOS)
