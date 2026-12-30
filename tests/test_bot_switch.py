"""Interruptor del bot: apagado, los mensajes entran igual y los atiende el equipo."""

from agent_with_whatsapp.app import app
from test_inbox import attention, inbox, listing, say, url, whatsapp  # noqa: F401
from test_resume import later, texts
from test_shop import ADMIN

BOT = "/api/admin/bot-settings"


async def switch(inbox, enabled):  # noqa: F811
    r = await inbox.staff.put(BOT, json={"enabled": enabled}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["enabled"] is enabled


async def test_needs_the_key(inbox):  # noqa: F811
    assert (await inbox.staff.get(BOT)).status_code == 401
    assert (await inbox.staff.put(BOT, json={"enabled": False})).status_code == 401
    assert (await inbox.staff.get(BOT, headers=ADMIN)).json() == {"enabled": True, "off_since": None}


async def test_whatsapp_messages_come_in_without_an_answer(inbox):  # noqa: F811
    await whatsapp(inbox, "hola", "A1")
    await switch(inbox, False)
    assert await attention(inbox) == 0  # lo que el bot ya contestó no espera a nadie
    await whatsapp(inbox, "quiero 2 limonadas", "A2")
    await later(inbox, 60)  # tampoco retoma el chat por la demora
    assert len(texts(inbox)) == 1 and await attention(inbox) == 1
    c = (await listing(inbox, "state=attention"))["items"][0]
    assert c["last_text"] == "quiero 2 limonadas" and c["waiting_since"]
    # El equipo contesta y deja de esperar; si vuelve a escribir, espera otra vez
    await inbox.staff.post(url(c, "/messages"), json={"text": "Claro"}, headers=ADMIN)
    assert texts(inbox)[-1] == "Claro" and await attention(inbox) == 0
    await whatsapp(inbox, "y una hamburguesa", "A3")
    assert await attention(inbox) == 1
    await inbox.staff.post(url(c, "/resolve"), headers=ADMIN)
    assert await attention(inbox) == 0
    await whatsapp(inbox, "gracias", "A4")
    assert await attention(inbox) == 0
    # Encendido, vuelve a contestar
    await switch(inbox, True)
    await whatsapp(inbox, "una limonada", "A5")
    assert "Limonada" in texts(inbox)[-1]


async def test_messages_already_queued_are_not_answered(inbox):  # noqa: F811
    from agent_with_whatsapp import handlers
    from conftest import wa_event
    from test_pipeline import CHAT, run_queue

    await handlers.dispatch(wa_event("hola", "A1"), inbox.ctx)
    await switch(inbox, False)
    await run_queue(inbox.ctx)
    assert texts(inbox) == [] and [h.content for h in await inbox.ctx.store.history("main", CHAT, 5)] == ["hola"]


async def test_web_chat(inbox):  # noqa: F811
    await switch(inbox, False)
    b = inbox.browser()
    r = await say(b, "hola, ¿tienen limonada?")
    assert r["text"] == "" and r["attended"]
    c = (await listing(inbox))["items"][0]
    assert c["web"] and c["state"] == "attention"
    assert (await inbox.staff.post(url(c, "/messages"), json={"text": "Sí"}, headers=ADMIN)).status_code == 204
    assert (await b.get("/api/chat")).json()["messages"][-1]["text"] == "Sí"
    assert app.state.web_chat.agent
