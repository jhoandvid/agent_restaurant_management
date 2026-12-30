from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from agent_with_whatsapp import handlers, pipeline
from agent_with_whatsapp.agents import Reply, Turn
from agent_with_whatsapp.agents.claude import ClaudeAgent, build_messages
from agent_with_whatsapp.app import app
from agent_with_whatsapp.evolution import IncomingMessage
from agent_with_whatsapp.shop import CustomerData, MemoryShop, extract_customer
from agent_with_whatsapp.shop.models import OrderIn
from conftest import wa_event
from test_shop import ADMIN, order

PHONE = "573001112233"


@pytest.mark.parametrize(("text", "name", "address"), [
    ("Hola, me llamo ana maría y quiero una pizza", "Ana María", ""),
    ("Buenas, soy Juan Pérez", "Juan Pérez", ""),
    ("mi nombre es Ana de la Cruz", "Ana de la Cruz", ""),
    ("Nombre: Luis Gómez\nDirección: Calle 10 # 5-20 apto 301\nTel: 300", "Luis Gómez", "Calle 10 # 5-20 apto 301"),
    ("para la cra 7a no. 45-12, barrio Centro, por favor", "", "cra 7a no. 45-12, barrio Centro"),
    ("Cll 80 sur 12 34 torre 2 y quiero dos hamburguesas", "", "Cll 80 sur 12 34 torre 2"),
    ("mi dirección es Km 5 vía La Calera. Gracias", "", "Km 5 vía La Calera"),
    ("Mz 5 casa 12", "", "Mz 5 casa 12"),
    ("me llamo Ana, vivo en la carrera 15 # 93-60. ¿cuánto demora?", "Ana", "carrera 15 # 93-60"),
    # Nada que guardar
    ("soy alérgica al maní", "", ""), ("me llamo la atención el precio", "", ""),
    ("¿cuál es la dirección?", "", ""), ("¿están en la calle 10 # 5-20?", "", ""),
    ("quedan en la calle 10 # 5-20?", "", ""), ("quiero 2 pizzas y 3 limonadas", "", ""), (None, "", ""),
])  # fmt: skip
def test_extract(text, name, address):
    assert extract_customer(text) == CustomerData(name=name, address=address)


async def test_messages_fill_the_customer_card(ctx):
    await handlers.dispatch(wa_event("hola", "A1"), ctx)
    c = await ctx.shop.customer(PHONE)
    assert (c.whatsapp_name, c.name, c.address) == ("Ana", "", "")
    await handlers.dispatch(wa_event("me llamo Ana Ruiz", "A2"), ctx)
    await handlers.dispatch(wa_event("Calle 1 # 2-3", "A3"), ctx)
    await handlers.dispatch(wa_event("gracias", "A4"), ctx)
    c = await ctx.shop.customer(PHONE)
    assert (c.name, c.address) == ("Ana Ruiz", "Calle 1 # 2-3")


async def test_who_is_not_a_customer(ctx):
    lid = wa_event("me llamo Ana", "L1")
    lid.data["key"]["remoteJid"] = "123456789012345@lid"
    await handlers.dispatch(lid, ctx)
    await handlers.dispatch(wa_event("hola", "G1", group=True), ctx)
    await handlers.dispatch(wa_event("me llamo Laura", "H1", from_me=True), ctx)
    ctx.settings.agent_allowed_numbers = "570000000000"
    await handlers.dispatch(wa_event("hola", "A1"), ctx)
    assert ctx.shop._customers == {}


async def test_agent_sees_history_and_saves_data(ctx):
    class Agent:
        async def reply(self, turn: Turn) -> Reply:
            self.turn = turn
            return Reply(text="ok", customer=CustomerData(address="Finca El Roble"))

    ctx.agent = Agent()
    await ctx.shop.create_order(OrderIn(**order(phone="3001112233")))
    await handlers.dispatch(wa_event("lo de siempre", "A1"), ctx)
    for key, msgs in await ctx.buffer.claim_due():
        await pipeline.process_batch(key, msgs, ctx)
    assert ctx.agent.turn.customer.orders == 1
    assert "Hamburguesa clásica" in build_messages(ctx.agent.turn)[-1]["content"]
    c = await ctx.shop.customer(PHONE)
    assert (c.name, c.address) == ("Ana", "Finca El Roble")


async def test_claude_saves_customer_and_then_replies(settings, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    calls = []
    answers = [
        NS(stop_reason="tool_use", content=[
            NS(type="tool_use", id="t1", name="save_customer", input={"name": "Ana", "address": ""})]),
        NS(stop_reason="end_turn", content=[NS(type="text", text="¡Hola, Ana!")]),
    ]

    async def create(**kw):
        calls.append(list(kw["messages"]))
        return answers[len(calls) - 1]

    agent = ClaudeAgent(settings)
    agent.client = NS(beta=NS(messages=NS(create=create)))
    msg = IncomingMessage.from_event(wa_event("aquí Ana", "A1"))
    reply = await agent.reply(Turn("main", msg.remote_jid, msg.number, "Ana", [msg]))
    assert reply == Reply(text="¡Hola, Ana!", customer=CustomerData(name="Ana"))
    assert calls[1][-1]["content"][0]["tool_use_id"] == "t1"


def test_admin_customers():
    app.state.shop = MemoryShop()
    client = TestClient(app)
    first = client.post("/api/orders", json=order(phone="300 111 2233")).json()
    client.post("/api/orders", json=order(customer_name="Impostor", address="Otra 1"))
    client.post("/api/orders", json=order(customer_name="Luis", phone="573009998877"))
    client.patch(f"/api/admin/orders/{first['id']}", json={"status": "cancelado"}, headers=ADMIN)

    def search(q=""):
        return client.get("/api/admin/customers", params={"q": q}, headers=ADMIN).json()

    assert [c["name"] for c in search()["items"]] == ["Luis", "Ana"]
    ana = search("ana")["items"][0]
    # Un pedido web no cambia los datos que ya había
    assert (ana["phone"], ana["address"], ana["orders"], ana["spent"]) == (PHONE, "Calle 1 # 2-3", 1, 55000)
    assert search("300 999")["total"] == 1
    assert client.get(f"/api/admin/orders?phone={PHONE}", headers=ADMIN).json()["total"] == 2
    url = f"/api/admin/customers/{PHONE}"
    assert client.patch(url, json={"address": "Nueva 5"}, headers=ADMIN).json()["name"] == "Ana"
    assert client.patch(url, json={"phone": "1"}, headers=ADMIN).status_code == 422
    assert client.patch("/api/admin/customers/1", json={"name": "x"}, headers=ADMIN).status_code == 404
    assert client.get("/api/admin/customers").status_code == client.patch(url, json={}).status_code == 401
