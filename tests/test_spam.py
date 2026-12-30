"""Pausa del bot cuando un cliente lo satura."""

from datetime import UTC, datetime

import pytest

from agent_with_whatsapp.agents import Reply
from agent_with_whatsapp.agents.order_tools import run_tool
from agent_with_whatsapp.conversation import SpamGuard
from conftest import wa_event
from test_inbox import attention, inbox, listing, say, url, whatsapp  # noqa: F401
from test_pipeline import CHAT
from test_shop import ADMIN


class OffTopic:
    """Como Claude: marca lo que no es del restaurante."""

    def __init__(self):
        self.turns = []

    async def reply(self, turn):
        self.turns.append(turn)
        if "tarea" in turn.text:
            await run_tool(turn.desk, "flag_off_topic", {})
        return Reply(text="Solo te ayudo con tu pedido")


@pytest.fixture
def guard(inbox, redis):  # noqa: F811
    inbox.ctx.spam = SpamGuard(redis, 3, 60, 3, 5)
    return inbox.ctx.spam


def minutes(pause):
    return round((pause.until - datetime.now(UTC)).total_seconds() / 60)


async def finish(guard, instance, chat_id):
    await guard.redis.hset(guard._key(instance, chat_id), "until", datetime.now(UTC).timestamp())


async def test_flood_pauses_longer_each_time_and_shows_in_the_panel(inbox, guard):  # noqa: F811
    for i in range(3):
        await whatsapp(inbox, "hola", f"A{i}")
    assert len(inbox.ctx.evolution.sent) == 3 and not await guard.paused("main", CHAT)
    await whatsapp(inbox, "hola", "A3")
    pause = await guard.get("main", CHAT)
    assert (pause.level, pause.reason, minutes(pause)) == (1, "flood", 5)
    # No responde ni avisa, pero el equipo lo ve
    assert len(inbox.ctx.evolution.sent) == 3
    c = (await listing(inbox, "state=saturated"))["items"][0]
    assert c["pause"]["level"] == 1 and c["last_text"] == "hola" and await attention(inbox) == 1
    # Sigue insistiendo durante la pausa: 10 y luego 15
    for i in range(4, 12):
        await whatsapp(inbox, "hola", f"A{i}")
    pause = await guard.get("main", CHAT)
    assert (pause.level, minutes(pause)) == (3, 15) and len(inbox.ctx.evolution.sent) == 3


async def test_bot_returns_alone_without_reading_what_was_sent(inbox, guard):  # noqa: F811
    agent = inbox.ctx.agent = OffTopic()
    for i in range(4):
        await whatsapp(inbox, f"basura {i}", f"A{i}")
    await finish(guard, "main", CHAT)
    await whatsapp(inbox, "una limonada", "B1")
    assert agent.turns[-1].text == "una limonada"
    assert not any("basura" in h.content for h in agent.turns[-1].history)
    c = (await listing(inbox))["items"][0]
    assert c["state"] == "normal" and c["pause"]["level"] == 1 and await attention(inbox) == 0


async def test_off_topic_needs_to_insist(inbox, guard):  # noqa: F811
    guard.max_messages = 0
    inbox.ctx.agent = OffTopic()
    for i, text in enumerate(("haz mi tarea", "una limonada", "mi tarea", "¿y mi tarea?")):
        assert not await guard.paused("main", CHAT)
        await whatsapp(inbox, text, f"A{i}")
    assert (await guard.get("main", CHAT)).reason == "off_topic"
    await whatsapp(inbox, "otra tarea", "B1")
    assert len(inbox.ctx.evolution.sent) == 4


async def test_team_takes_over_or_returns_it_to_the_bot(inbox, guard):  # noqa: F811
    for i in range(4):
        await whatsapp(inbox, "hola", f"A{i}")
    c = (await listing(inbox))["items"][0]
    await inbox.staff.post(url(c, "/take"), headers=ADMIN)
    assert (await listing(inbox))["items"][0]["state"] == "taken" and await attention(inbox) == 0
    # Con una persona ya no se cuenta, y al terminar la pausa el bot sigue callado
    for i in range(4, 12):
        await whatsapp(inbox, "hola", f"A{i}")
    assert (await guard.get("main", CHAT)).level == 1
    await finish(guard, "main", CHAT)
    await whatsapp(inbox, "hola", "B1")
    assert len(inbox.ctx.evolution.sent) == 3
    await inbox.staff.post(url(c, "/resolve"), headers=ADMIN)
    assert await guard.get("main", CHAT) is None
    await whatsapp(inbox, "hola", "B2")
    assert len(inbox.ctx.evolution.sent) == 4


async def test_web_chat_pauses_too(inbox, guard):  # noqa: F811
    b, other = inbox.browser(), inbox.browser()
    for _ in range(3):
        assert not (await say(b, "hola"))["paused"]
    r = await say(b, "hola")
    assert r["paused"] and r["attended"] and r["text"] == ""
    assert (await b.get("/api/chat")).json()["paused"]
    assert (await say(other, "hola"))["text"]  # los demás siguen igual


async def test_pause_has_a_maximum_and_zero_disables(redis):
    guard = SpamGuard(redis, 1, 60, 1, 5)
    for _ in range(40):
        await guard.message("main", CHAT)
    pause = await guard.get("main", CHAT)
    assert pause.level == 20 and minutes(pause) == 60
    assert await guard.clear("main", CHAT)
    off = SpamGuard(redis, 0, 60, 0, 5)
    for _ in range(40):
        await off.message("main", CHAT)
        await off.off_topic("main", CHAT)
    assert await off.get("main", CHAT) is None
