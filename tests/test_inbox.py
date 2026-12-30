"""Bandeja del panel, casos y cambios a pedidos hechos. En memoria y, con TEST_DATABASE_URL, también en Postgres."""

import asyncio
import os
from types import SimpleNamespace as NS
from urllib.parse import quote

import httpx
import pytest

from agent_with_whatsapp import handlers, webchat
from agent_with_whatsapp.agents.claude import TRANSFER_TOOL, transfer_reply
from agent_with_whatsapp.agents.generic import GenericAgent
from agent_with_whatsapp.agents.guided import GuidedAgent, case_reply
from agent_with_whatsapp.app import app
from agent_with_whatsapp.conversation import PostgresStore
from agent_with_whatsapp.shop import DeskError, InKitchen, OrderDesk, PostgresShop
from agent_with_whatsapp.shop.models import OrderIn, OrderLineIn
from conftest import wa_event
from test_pipeline import CHAT, run_queue
from test_shop import ADMIN, order

PG = os.environ.get("TEST_DATABASE_URL", "")
INBOX = "/api/admin/conversations"


@pytest.fixture(params=["memory", *(["postgres"] if PG else [])])
async def inbox(request, ctx):
    if request.param == "postgres":
        ctx.store = await PostgresStore.connect(PG)
        await ctx.store.pool.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        await ctx.store.close()
        ctx.store = await PostgresStore.connect(PG)
        ctx.shop = await PostgresShop.create(ctx.store.pool)
    ctx.agent = GuidedAgent(ctx.settings)
    app.state.shop, app.state.ctx, app.state.web_chat = ctx.shop, ctx, webchat.WebChat(ctx.settings)
    clients = []

    def browser():
        clients.append(httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test"))
        return clients[-1]

    yield NS(ctx=ctx, browser=browser, staff=browser())
    for c in clients:
        await c.aclose()
    del app.state.web_chat, app.state.ctx
    await ctx.store.close()


async def say(c, text):
    r = await c.post("/api/chat", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


async def listing(inbox, query=""):
    return (await inbox.staff.get(f"{INBOX}?{query}", headers=ADMIN)).json()


def url(c, action=""):
    return f"{INBOX}/{quote(c['instance'], safe='')}/{quote(c['chat_id'], safe='')}{action}"


async def attention(inbox):
    r = await inbox.staff.get("/api/admin/summary?since=2020-01-01T00:00:00Z", headers=ADMIN)
    return r.json()["attention"]


async def whatsapp(inbox, text, msg_id):
    await handlers.dispatch(wa_event(text, msg_id), inbox.ctx)
    await run_queue(inbox.ctx)


async def test_web_claim_goes_red_amber_red_and_resolved(inbox):
    b = inbox.browser()
    r = await say(b, "tengo una queja, el pedido llegó frío")
    assert r["attended"] and "encargado" in r["text"]
    page = await listing(inbox)
    c = page["items"][0]
    assert (c["state"], c["case"]["kind"], c["web"]) == ("attention", "reclamo", True)
    assert page["counts"] == {"attention": 1} and await attention(inbox) == 1
    # El bot calla; la respuesta del equipo le llega al cliente
    assert (await say(b, "¿hola?"))["text"] == ""
    sent = await inbox.staff.post(url(c, "/messages"), json={"text": "Hola, soy Laura"}, headers=ADMIN)
    assert sent.status_code == 204
    history = (await b.get("/api/chat")).json()
    assert history["attended"] and (history["messages"][-1]["role"], history["messages"][-1]["text"]) == ("human", "Hola, soy Laura")
    assert (await listing(inbox))["items"][0]["state"] == "in_progress" and await attention(inbox) == 0
    await say(b, "gracias, pero sigue frío")
    assert (await listing(inbox, "state=attention&q=sigue"))["total"] == 1
    assert (await inbox.staff.post(url(c, "/resolve"), headers=ADMIN)).status_code == 204
    assert (await listing(inbox))["items"][0]["state"] == "normal"
    assert "Puedo tomar tu pedido" in (await say(b, "hola"))["text"]


async def test_silence_does_not_expire_while_the_case_is_open(inbox):
    await whatsapp(inbox, "quiero hablar con un asesor", "A1")
    await inbox.ctx.handoff.release("main", CHAT)  # como si venciera HANDOFF_TTL_HOURS
    await whatsapp(inbox, "¿siguen ahí?", "A2")
    assert len(inbox.ctx.evolution.sent) == 1
    c = (await listing(inbox))["items"][0]
    assert (c["name"], c["phone"], c["state"], c["last_text"]) == ("Ana", "573001112233", "attention", "¿siguen ahí?")


async def test_only_one_case_per_chat_keeps_the_first_date(inbox):
    store = inbox.ctx.store
    await store.open_case("main", CHAT, "humano", "uno", None)
    first = await store.case("main", CHAT)
    await store.open_case("main", CHAT, "reclamo", "dos", 7)
    again = await store.case("main", CHAT)
    assert (again.kind, again.reason, again.order_number, again.created_at) == ("reclamo", "dos", 7, first.created_at)
    assert await store.resolve_case(CHAT) and not await store.resolve_case(CHAT)


async def test_longest_wait_first(inbox):
    for n in (1, 2, 3):
        await inbox.ctx.store.add("main", f"57300000000{n}@s.whatsapp.net", "user", "hola")
    for n in (2, 1):
        await inbox.ctx.store.open_case("main", f"57300000000{n}@s.whatsapp.net", "humano", "x", None)
    assert [c["phone"][-1] for c in (await listing(inbox))["items"]] == ["2", "1", "3"]


async def test_whatsapp_reply_is_not_duplicated(inbox):
    await whatsapp(inbox, "quiero hablar con un asesor", "A1")
    c = (await listing(inbox))["items"][0]
    assert (await inbox.staff.post(url(c, "/messages"), json={"text": "Con gusto"}, headers=ADMIN)).status_code == 204
    await handlers.dispatch(wa_event("Con gusto", "OTRO", from_me=True, event="send.message"), inbox.ctx)
    detail = (await inbox.staff.get(url(c), headers=ADMIN)).json()
    assert [m["text"] for m in detail["messages"] if m["role"] == "human"] == ["Con gusto"]
    assert detail["conversation"]["state"] == "in_progress" and detail["customer"]["phone"] == "573001112233"


async def test_failed_whatsapp_reply_is_not_shown_as_sent(inbox, monkeypatch):
    await whatsapp(inbox, "quiero hablar con un asesor", "A1")
    c = (await listing(inbox))["items"][0]

    async def down(*a, **kw):
        raise httpx.ConnectError("desconectado")

    monkeypatch.setattr(inbox.ctx.evolution, "send_text", down)
    r = await inbox.staff.post(url(c, "/messages"), json={"text": "Hola"}, headers=ADMIN)
    assert r.status_code == 502 and "WhatsApp" in r.json()["detail"]
    assert (await listing(inbox))["items"][0]["state"] == "attention"


async def test_take_and_no_agent(inbox):
    inbox.ctx.agent = None
    await handlers.dispatch(wa_event("hola", "A1"), inbox.ctx)
    c = (await listing(inbox))["items"][0]
    assert c["state"] == "normal" and c["last_text"] == "hola"
    await inbox.staff.post(url(c, "/take"), headers=ADMIN)
    assert (await listing(inbox, "state=taken"))["total"] == 1
    assert (await inbox.staff.get(f"{INBOX}/main/nadie", headers=ADMIN)).status_code == 404


async def test_customer_edits_and_cancels_only_while_new(inbox):
    b = inbox.browser()
    o = (await b.post("/api/orders", json=order())).json()  # 2 hamburguesas y 1 limonada
    path = f"/api/orders/{o['id']}"
    await inbox.ctx.shop.update_product(1, {"price": 30000})  # la de antes conserva 24.000
    r = await b.patch(path, json={"items": [{"product_id": 1, "quantity": 3}, {"product_id": 8, "quantity": 1}]})
    assert r.status_code == 200 and r.json()["total"] == 2 * 24000 + 30000 + 13000
    assert (await b.patch(path, json={"items": []})).status_code == 422
    await inbox.ctx.shop.update_product(3, {"available": False})
    assert (await b.patch(path, json={"items": [{"product_id": 3, "quantity": 1}]})).status_code == 409
    # Otro navegador lo ve con el enlace, pero no lo toca
    other = inbox.browser()
    await say(other, "hola")
    assert (await other.get(path)).status_code == 200
    for call in (other.patch(path, json={"items": [{"product_id": 1, "quantity": 1}]}), other.post(f"{path}/cancel"),
                 other.post(f"{path}/help", json={"kind": "cambio"})):
        assert (await call).status_code == 403
    # En cocina ya no: lo revisa un encargado
    await inbox.ctx.shop.set_status(o["id"], "preparando")
    for r in (await b.patch(path, json={"items": [{"product_id": 1, "quantity": 1}]}), await b.post(f"{path}/cancel")):
        assert r.status_code == 409 and r.json()["detail"]["in_kitchen"]
    assert (await b.post(f"{path}/help", json={"kind": "cancelacion", "text": "Me equivoqué"})).status_code == 204
    c = (await listing(inbox))["items"][0]
    assert (c["state"], c["case"]["kind"], c["case"]["order_number"], c["name"]) == ("attention", "cancelacion", o["number"], "Ana")
    detail = (await inbox.staff.get(url(c), headers=ADMIN)).json()
    assert [x["id"] for x in detail["orders"]] == [o["id"]] and detail["reachable"]
    # Si el encargado lo devuelve a "nuevo", el cliente ya puede cancelarlo
    await inbox.ctx.shop.set_status(o["id"], "nuevo")
    assert (await b.post(f"{path}/cancel")).json()["status"] == "cancelado"
    assert not (await b.post(f"{path}/cancel")).json()["detail"]["in_kitchen"]


async def test_kitchen_and_customer_at_the_same_time(inbox):
    shop = inbox.ctx.shop
    for _ in range(8):
        o = await shop.create_order(OrderIn(**order()))
        edited, cooked = await asyncio.gather(
            shop.edit_order(o.id, [OrderLineIn(product_id=7, quantity=1)]), shop.set_status(o.id, "preparando"),
        )
        final = await shop.order(o.id)
        # Gana uno: la cocina recibe el pedido ya editado, o el cambio se rechaza entero
        assert cooked.items == final.items and final.total == (7000 if edited else 55000)


async def test_bot_applies_the_rules(inbox):
    b = inbox.browser()
    o = (await b.post("/api/orders", json=order())).json()
    r = await say(b, "quiero cambiar mi pedido")
    assert r["order"]["id"] == o["id"] and not r["attended"]
    await inbox.ctx.shop.set_status(o["id"], "listo")
    r = await say(b, "quiero cancelar mi pedido")
    assert "ya entró a cocina" in r["text"] and r["attended"]
    assert (await listing(inbox))["items"][0]["case"]["kind"] == "cancelacion"


async def test_edit_tool_changes_one_product(inbox):
    o = await inbox.ctx.shop.create_order(OrderIn(**order()))
    desk = await OrderDesk.open(inbox.ctx.shop, "wa:1", o.phone)
    assert (await desk.set_order_quantity(o.number, 7, 0)).total == 48000
    with pytest.raises(DeskError, match="vacío"):
        await desk.set_order_quantity(o.number, 1, 0)
    await inbox.ctx.shop.set_status(o.id, "en_camino")
    with pytest.raises(InKitchen):
        await desk.set_order_quantity(o.number, 1, 1)


async def test_case_survives_when_the_customer_forgets_the_chat(inbox):
    b = inbox.browser()
    await say(b, "tengo un reclamo")
    await b.delete("/api/chat")
    c = (await listing(inbox))["items"][0]
    detail = (await inbox.staff.get(url(c), headers=ADMIN)).json()
    assert detail["messages"] == [] and not detail["reachable"] and c["case"]["reason"] == "tengo un reclamo"
    assert (await inbox.staff.post(url(c, "/messages"), json={"text": "Hola"}, headers=ADMIN)).status_code == 409


async def test_chatwoot_resolves_the_case(inbox):
    await whatsapp(inbox, "quiero hablar con un asesor", "A1")
    payload = {"event": "conversation_status_changed", "status": "resolved", "meta": {"sender": {"identifier": CHAT}}}
    r = await inbox.staff.post("/webhook/chatwoot?token=test-webhook-secret-0123456789", json=payload)
    assert r.json() == {"released": 1} and await attention(inbox) == 0


async def test_generic_agent_escalates_too(inbox):
    inbox.ctx.agent = GenericAgent(inbox.ctx.settings)
    await whatsapp(inbox, "hola", "A1")
    await whatsapp(inbox, "quiero cancelar el pedido 12", "A2")
    case = (await listing(inbox))["items"][0]["case"]
    assert (case["kind"], case["order_number"]) == ("cancelacion", 12)


@pytest.mark.parametrize(("text", "kind"), [
    ("El pollo llegó frío", "reclamo"), ("me faltó una limonada", "reclamo"), ("no me ha llegado el pedido", "reclamo"),
    ("quiero hablar con alguien", "humano"), ("un arroz para una persona", None), ("té frío", None),
    ("la dirección está mal", None), ("me faltó decirte que sin cebolla", None), ("un café y dos pandebonos", None),
])
def test_what_counts_as_a_case(text, kind):
    reply = case_reply(text)
    assert (reply.case_kind if reply else None) == kind


def test_claude_transfer_carries_the_kind():
    assert set(TRANSFER_TOOL["input_schema"]["required"]) == set(TRANSFER_TOOL["input_schema"]["properties"])
    r = transfer_reply({"kind": "cambio", "order_number": 0, "reason": "x", "message_to_customer": "Ya te atienden"})
    assert r.handoff and r.case_kind == "cambio" and r.order_number is None
