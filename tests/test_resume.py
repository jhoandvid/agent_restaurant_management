"""El bot retoma los chats que el equipo no contestó."""

from datetime import UTC, datetime, timedelta

import pytest

from agent_with_whatsapp.app import app
from agent_with_whatsapp.conversation.cases import is_closing
from agent_with_whatsapp.resume import SORRY, SORRY_CASE, sweep
from test_inbox import attention, inbox, listing, say, url, whatsapp  # noqa: F401
from test_payments import pay, photo, staff_order, whatsapp_order  # noqa: F401
from test_pipeline import CHAT, run_queue
from test_shop import ADMIN


async def later(inbox, minutes=11):  # noqa: F811
    await sweep(inbox.ctx, app.state.web_chat, datetime.now(UTC) + timedelta(minutes=minutes))
    await run_queue(inbox.ctx)


async def take(inbox):  # noqa: F811
    c = (await listing(inbox))["items"][0]
    await inbox.staff.post(url(c, "/take"), headers=ADMIN)
    return c


def texts(inbox):  # noqa: F811
    return [m["text"] for m in inbox.ctx.evolution.sent]


async def test_bot_answers_what_the_team_did_not(inbox):  # noqa: F811
    await whatsapp(inbox, "hola", "A1")
    await take(inbox)
    await whatsapp(inbox, "quiero 2 limonadas", "A2")
    await later(inbox, 9)
    assert len(texts(inbox)) == 1
    await later(inbox)
    assert texts(inbox)[1].startswith(SORRY) and "2 × Limonada" in texts(inbox)[1]
    # No se repite ni se guarda dos veces, y el bot sigue atendiendo
    await later(inbox, 30)
    history = await inbox.ctx.store.history("main", CHAT, 20)
    assert [h.role for h in history] == ["user", "assistant", "user", "assistant"] and len(texts(inbox)) == 2
    await whatsapp(inbox, "ver carta", "A3")
    assert len(texts(inbox)) == 3


async def test_case_stays_open_and_the_team_can_take_it_back(inbox):  # noqa: F811
    await whatsapp(inbox, "tengo una queja", "A1")
    await later(inbox)
    assert texts(inbox)[1:] == [SORRY_CASE]
    c = (await listing(inbox))["items"][0]
    assert c["state"] == "attention" and c["bot_back"] and await attention(inbox) == 1
    await whatsapp(inbox, "una limonada", "A2")
    assert "1 × Limonada" in texts(inbox)[2]
    # Vuelve a pedir una persona: calla otra vez, pero no repite la disculpa sola
    await whatsapp(inbox, "quiero hablar con un asesor", "A3")
    sent = len(texts(inbox))
    await whatsapp(inbox, "ok", "A4")
    await later(inbox)
    assert len(texts(inbox)) == sent
    await inbox.staff.post(url(c, "/messages"), json={"text": "Hola, soy Laura"}, headers=ADMIN)
    sent = len(texts(inbox))
    await whatsapp(inbox, "hola Laura", "A5")
    assert len(texts(inbox)) == sent and not (await listing(inbox))["items"][0]["bot_back"]


async def test_old_cases_are_left_to_the_team(inbox):  # noqa: F811
    await whatsapp(inbox, "tengo una queja", "A1")
    await later(inbox, 25 * 60)
    assert len(texts(inbox)) == 1 and not (await listing(inbox))["items"][0]["bot_back"]


async def test_nothing_to_do_if_the_team_answered(inbox):  # noqa: F811
    await whatsapp(inbox, "tengo una queja", "A1")
    c = (await listing(inbox))["items"][0]
    await inbox.staff.post(url(c, "/messages"), json={"text": "Ya te ayudo"}, headers=ADMIN)
    await later(inbox, 60)
    assert texts(inbox)[-1] == "Ya te ayudo" and not (await listing(inbox))["items"][0]["bot_back"]


async def test_web_chat_is_resumed_with_its_cart(inbox):  # noqa: F811
    b = inbox.browser()
    await say(b, "hola")
    await take(inbox)
    assert (await say(b, "una limonada"))["text"] == ""
    await later(inbox)
    chat = (await b.get("/api/chat")).json()
    assert chat["messages"][-1]["text"].startswith(SORRY) and not chat["attended"] and chat["cart"] == {"7": 1}
    assert (await b.get("/api/chat")).json()["cart"] is None


async def test_receipt_sent_while_nobody_answered(pay):  # noqa: F811
    await whatsapp_order(pay)
    await take(pay)
    await photo(pay, "P1")
    assert (await staff_order(pay))["payment"] == "pendiente"
    await later(pay)
    assert (await staff_order(pay))["payment"] == "en_revision"


@pytest.mark.parametrize(("text", "closing"), [
    ("ok, muchas gracias", True), ("👍", True), ("¿ok?", False), ("[imageMessage]", False), ("gracias, ¿y mi pedido?", False),
])
def test_closing(text, closing):
    assert is_closing(text) is closing
