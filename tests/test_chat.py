"""Pedidos conversando: agente guiado, herramientas de Claude y sesión de la web."""

import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from agent_with_whatsapp import handlers, pipeline, webchat
from agent_with_whatsapp.agents import Turn
from agent_with_whatsapp.agents.base import WEB
from agent_with_whatsapp.agents.claude import ClaudeAgent
from agent_with_whatsapp.agents.guided import GuidedAgent, find_products
from agent_with_whatsapp.agents.order_tools import run_tool
from agent_with_whatsapp.app import app
from agent_with_whatsapp.evolution import IncomingMessage
from agent_with_whatsapp.shop import DeskError, MemoryShop, OrderDesk
from agent_with_whatsapp.shop.models import CustomerData, Product, ProductIn
from conftest import wa_event
from test_shop import ADMIN, order

PHONE = "573001112233"


@pytest.fixture
def web(ctx):
    app.state.shop, app.state.ctx, app.state.web_chat = ctx.shop, ctx, webchat.WebChat(ctx.settings)
    yield lambda: Browser(TestClient(app))
    del app.state.web_chat


class Browser:
    """Un navegador: guarda la cookie y el carrito, como la página."""

    def __init__(self, client):
        self.client, self.cart = client, {}

    def say(self, text):
        r = self.client.post("/api/chat", json={"text": text, "cart": self.cart})
        assert r.status_code == 200, r.text
        self.cart = r.json()["cart"]
        return r.json()


def first_order(b):
    b.say("quiero 2 hamburguesas y una limonada")
    b.say("Finalizar pedido")
    b.say("Domicilio")
    b.say("Calle 10 # 5-20 apto 301")
    b.say("Ana Ruiz")
    summary = b.say("300 111 2233")
    assert "$55.000" in summary["text"] and "Calle 10 # 5-20 apto 301" in summary["text"]
    return b.say("Confirmar pedido")


def test_web_order_from_start_to_finish(web, ctx):
    b = web()
    done = first_order(b)
    assert done["order"]["total"] == 55000 and done["cart"] == {} and "phone" not in done["order"]
    # Otro día, el mismo navegador: ya sabe la dirección y pregunta si es ahí
    b.say("hola")
    b.say("una pizza")
    b.say("finalizar pedido")
    r = b.say("domicilio")
    assert "Ya tengo registrada" in r["text"] and "Calle 10 # 5-20 apto 301" in r["text"]
    assert "¿Lo confirmo?" in b.say("Sí, a esa dirección")["text"]
    assert b.say("sí")["order"]["number"] == 2
    # Estado, cancelar y repetir
    assert "#2: recibido" in b.say("mis pedidos")["text"]
    b.client.patch(f"/api/admin/orders/{done['order']['id']}", json={"status": "preparando"}, headers=ADMIN)
    assert "Cancelé tu pedido #2" in b.say("cancelar pedido #2")["text"]
    b.say("repetir último pedido")
    assert b.cart == {"2": 1}
    late = b.say("cancelar pedido #1")
    assert "ya entró a cocina" in late["text"] and late["attended"]


def test_web_never_reveals_data_of_a_typed_phone(web, ctx):
    first_order(web())
    stranger = web()
    stranger.say("una limonada")
    stranger.say("finalizar pedido")
    assert "Calle 10" not in stranger.say("domicilio")["text"]
    stranger.say("Otra casa 99")
    stranger.say("Eve")
    texts = [stranger.say("3001112233")["text"], stranger.say("mis pedidos")["text"], stranger.say("cancelar pedido #1")["text"]]
    assert not any("Calle 10" in t or "Cancelé" in t or "Ana" in t for t in texts)
    assert stranger.client.get("/api/chat").json()["profile"]["address"] == "Otra casa 99"


def test_session_cookie_history_and_forget(web):
    b = web()
    assert b.client.get("/api/chat").json() == {
        "messages": [], "profile": {"name": "", "phone": "", "address": ""}, "attended": False, "paused": False, "receipt_for": None, "cart": None,
    }
    r = b.client.post("/api/chat", json={"text": "hola"})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert [m["role"] for m in b.client.get("/api/chat").json()["messages"]] == ["user", "assistant"]
    assert b.client.delete("/api/chat").status_code == 204
    assert b.client.get("/api/chat").json()["messages"] == []


def test_form_order_is_remembered_by_the_browser(web):
    b = web()
    b.client.post("/api/orders", json=order())
    assert b.client.get("/api/chat").json()["profile"] == {"name": "Ana", "phone": PHONE, "address": "Calle 1 # 2-3"}
    assert "#1" in b.say("mis pedidos")["text"]


def test_cart_changed_on_the_page_needs_new_confirmation(web):
    b = web()
    b.client.post("/api/orders", json=order())
    b.cart = {"7": 1}
    b.say("finalizar pedido")
    b.say("recoger")
    b.cart = {"7": 5}
    r = b.say("confirmar pedido")
    assert r["order"] is None and "$35.000" in r["text"]
    assert b.say("confirmar pedido")["order"]["total"] == 35000


def test_checkout_button_is_not_taken_as_data(web):
    b = web()
    b.say("una limonada")
    b.say("finalizar pedido")
    b.say("domicilio")
    assert "A qué dirección" in b.say("Finalizar pedido")["text"]
    b.say("Calle 1 # 2-3")
    assert "A nombre de quién" in b.say("Finalizar pedido")["text"]
    assert b.client.get("/api/chat").json()["profile"] == {"name": "", "phone": "", "address": "Calle 1 # 2-3"}


def test_limits(web, ctx, monkeypatch):
    b = web()
    assert b.client.post("/api/chat", json={"text": " "}).status_code == 422
    assert b.client.post("/api/chat", json={"text": "x" * 501}).status_code == 422
    assert b.client.post("/api/chat", json={"text": "x", "cart": {"1": 51}}).status_code == 422
    monkeypatch.setattr(webchat, "RATE_LIMIT", 2)
    b.say("hola"), b.say("hola")
    assert b.client.post("/api/chat", json={"text": "hola"}).status_code == 429


def test_web_falls_back_to_guided(web, ctx):
    calls = []

    class Broken:
        async def reply(self, turn):
            calls.append(turn)
            raise RuntimeError

    b = web()
    app.state.web_chat.agent = Broken()
    app.state.web_chat.daily_limit = 1
    assert "Escríbeme tu pedido" in b.say("hola")["text"]
    assert "Escríbeme tu pedido" in b.say("hola")["text"]
    assert len(calls) == 1  # el segundo ya pasó el límite diario


def test_guided_small_talk(web):
    b = web()
    assert b.say("Hola, buenas tardes")["text"].startswith("¡Buenas tardes! ¿Qué te provoca hoy?")
    assert "¡Hola" in b.say("hola, ¿cómo están?")["text"]
    assert "asesor" in b.say("¿hasta qué hora atienden?")["text"]
    assert "asesor" in b.say("Hola, ¿ustedes hacen envíos a Las Lomas?")["text"]
    assert b.say("mil gracias")["text"] == "¡Con gusto! Que estés bien."
    b.say("una limonada")
    r = b.say("gracias")
    assert "sin confirmar" in r["text"] and "Finalizar pedido" in r["options"]


def test_store_says_if_there_is_chat(web):
    c = web().client
    assert c.get("/api/store").json()["chat"] is True
    app.state.web_chat.agent = None
    assert c.get("/api/store").json()["chat"] is False
    assert c.post("/api/chat", json={"text": "hola"}).status_code == 404


async def test_whatsapp_knows_the_address_of_a_known_customer(ctx):
    ctx.agent = GuidedAgent(ctx.settings)
    await ctx.shop.customer_wrote(PHONE, "Ana", CustomerData(name="Ana Ruiz", address="Calle 1 # 2-3"))
    for i, text in enumerate(("2 limonadas", "finalizar", "a domicilio", "sí", "confirmo")):
        await handlers.dispatch(wa_event(text, f"A{i}"), ctx)
        for key, msgs in await ctx.buffer.claim_due():
            await pipeline.process_batch(key, msgs, ctx)
    sent = [m["text"] for m in ctx.evolution.sent]
    assert "Ya tengo registrada esta dirección:\nCalle 1 # 2-3" in sent[2] and "Puedes responder: Sí" in sent[2]
    o = next(iter(ctx.shop._orders.values()))
    assert (o.phone, o.address, o.total) == (PHONE, "Calle 1 # 2-3", 14000)


async def test_desk_rules():
    shop = MemoryShop()
    desk = await OrderDesk.open(shop, "wa:1", PHONE)
    with pytest.raises(DeskError, match="vacío"):
        await desk.place("recoger")
    with pytest.raises(DeskError):
        await desk.set_quantity(999, 1)
    with pytest.raises(DeskError):
        await desk.set_quantity(1, 51)
    with pytest.raises(DeskError, match="WhatsApp"):
        await desk.save_customer(phone="3009998877")
    await desk.set_quantity(1, 1)
    with pytest.raises(DeskError, match="nombre, dirección"):
        await desk.place("domicilio")
    await desk.save_customer(name="Ana")
    with pytest.raises(DeskError, match="no ha visto el total"):
        await desk.place("recoger")
    await desk.quote()
    await shop.update_product(1, {"price": 25000})
    with pytest.raises(DeskError, match="precios cambiaron"):
        await desk.place("recoger")
    await shop.update_product(1, {"available": False})
    assert (await desk.cart()).removed == 1


async def test_same_total_with_other_products_needs_new_confirmation():
    shop = MemoryShop()
    await shop.update_product(2, {"price": 24000})
    desk = await OrderDesk.open(shop, "wa:1", PHONE)
    await desk.save_customer(name="Ana")
    await desk.set_quantity(1, 1)
    await desk.quote()
    await desk.set_quantity(1, 0)
    await desk.set_quantity(2, 1)
    with pytest.raises(DeskError, match="cambiaron"):
        await desk.place("recoger")


async def test_price_changed_while_placing(monkeypatch):
    shop = MemoryShop()
    desk = await OrderDesk.open(shop, "wa:1", PHONE)
    await desk.save_customer(name="Ana")
    await desk.set_quantity(1, 1)
    await desk.quote()
    create = shop.create_order

    async def late(data, chat):
        await shop.update_product(1, {"price": 99000})
        return await create(data, chat)

    monkeypatch.setattr(shop, "create_order", late)
    with pytest.raises(DeskError, match="acaba de cambiar"):
        await desk.place("recoger")
    assert desk.placed is None and not shop._orders


async def test_calculate_total_tool():
    desk = await OrderDesk.open(MemoryShop(), "web:x")
    items = [{"product_id": 1, "quantity": 2}, {"product_id": 7, "quantity": 1}, {"product_id": 1, "quantity": 1}]
    content, failed = await run_tool(desk, "calculate_total", {"items": items})
    result = json.loads(content)
    assert not failed and result["total"] == "$79.000"
    assert [i["subtotal"] for i in result["lines"]] == ["$72.000", "$7.000"]
    assert desk.memory.cart == {}
    for bad in ({"product_id": 999, "quantity": 1}, {"product_id": 1, "quantity": -1}, {"product_id": 1, "quantity": 51}):
        assert (await run_tool(desk, "calculate_total", {"items": [bad]}))[1]


async def test_find_products():
    shop = MemoryShop()
    await shop.add_product(ProductIn(name="Pizza hawaiana", price=1, category="x"))
    menu = await shop.products()

    def found(text):
        items, unsure = find_products(text, menu)
        return [(p.id, n) for p, n in items], [p.id for p in unsure]

    assert found("Quiero dos hamburguesas, 3 limonadas y papas") == ([(1, 2), (7, 3), (5, 1)], [])
    assert found("una pizza de pepperoni") == ([(2, 1)], [])
    assert found("una pizza") == ([], [2, 9])
    assert found("hola, ¿cómo están?") == ([], [])


async def test_find_products_in_the_bakery_menu():
    carta = json.loads((Path(__file__).parent.parent / "carta" / "carta.json").read_text("utf-8"))
    menu = [Product(id=i, available=True, **p) for i, p in enumerate(carta, start=1)]

    def found(text):
        items, unsure = find_products(text, menu)
        return [(p.name, n) for p, n in items], [p.name for p in unsure]

    for p in menu:  # cada producto se puede pedir por su nombre, sin arrastrar otros
        assert found(f"quiero 2 {p.name}") == ([(p.name, 2)], [])
    assert found("un arroz con pollo y dos croissants de chocolate") == (
        [("Arroz con pollo", 1), ("Croissant de chocolate", 2)], [])
    assert found("limonada natural y limonada de coco") == ([("Limonada natural", 1), ("Limonada de coco", 1)], [])
    assert found("3 patacones") == ([("Porción de patacones", 3)], [])
    assert found("te pido una limonada") == ([], ["Limonada de coco", "Limonada natural"])


async def test_claude_takes_an_order_with_tools(settings):
    settings.anthropic_api_key = "test"
    shop = MemoryShop()
    desk = await OrderDesk.open(shop, "web:x")

    def use(name, /, **data):
        return NS(type="tool_use", id=name, name=name, input=data)

    steps = [
        [use("get_menu"), use("update_cart", product_id=1, quantity=2)],
        [use("save_customer", name="Ana", address="Finca El Roble", phone="3001112233")],
        # En el mismo turno el cliente todavía no ha visto el total: no se puede crear
        [use("show_total"), use("place_order", delivery="domicilio", address="", notes="")],
        [NS(type="text", text="¿Lo confirmo?")],
        [use("place_order", delivery="domicilio", address="", notes="sin cebolla")],
        [use("show_to_customer", product_ids=[7], options=["Mis pedidos"])],
        [NS(type="text", text="¡Listo! Pedido #1")],
    ]
    calls = []

    async def create(**kw):
        calls.append({**kw, "messages": list(kw["messages"])})
        content = steps[len(calls) - 1]
        return NS(stop_reason="tool_use" if content[0].type == "tool_use" else "end_turn", content=content)

    agent = ClaudeAgent(settings)
    agent.client = NS(beta=NS(messages=NS(create=create)))
    msg = IncomingMessage.from_web(WEB, "web:x", "lo de siempre")
    reply = await agent.reply(Turn(WEB, "web:x", "", None, [msg], desk=desk))
    assert reply.text == "¿Lo confirmo?\n\nTu pedido:\n2 × Hamburguesa clásica: $48.000\nTotal: $48.000"
    assert desk.placed is None and calls[3]["messages"][-1]["content"][1]["is_error"]
    desk = await OrderDesk.open(shop, "web:x")  # el siguiente mensaje: lo mostrado quedó guardado
    msg = IncomingMessage.from_web(WEB, "web:x", "sí")
    reply = await agent.reply(Turn(WEB, "web:x", "", None, [msg], desk=desk))
    assert reply.text == "¡Listo! Pedido #1"
    assert (desk.placed.address, desk.placed.notes, desk.placed.total) == ("Finca El Roble", "sin cebolla", 48000)
    assert [p.id for p in desk.products] == [7] and desk.options == ["Mis pedidos"]
    results = [m["content"][0] for m in calls[-1]["messages"][2::2]]
    assert [r["is_error"] for r in results] == [False, False]
    names = {t["name"] for t in calls[0]["tools"]}
    assert {"transfer_to_human", "edit_order"} <= names and all(t["strict"] for t in calls[0]["tools"])


async def test_personal_agent_only_serves_its_owner(web, ctx, monkeypatch):
    from agent_with_whatsapp.agents import personal

    with pytest.raises(ValueError, match="setup-token"):
        personal.PersonalAgent(ctx.settings)
    ctx.settings.claude_code_oauth_token = "x"
    seen = []

    async def query(*, prompt, options):
        seen.append(options)
        yield personal.ResultMessage("success", 1, 1, False, 1, "s", result="Hola desde Claude")

    monkeypatch.setattr(personal, "query", query)
    agent = app.state.web_chat.agent = personal.PersonalAgent(ctx.settings)
    b = web()
    app.state.web_chat.agent = agent
    say = lambda url, **h: b.client.post(url + "/api/chat", json={"text": "hola"}, headers=h).json()["text"]  # noqa: E731
    assert say("http://localhost:7400") == "Hola desde Claude"
    assert "Escríbeme tu pedido" in say("http://mirestaurante.com")
    assert "Escríbeme tu pedido" in say("http://localhost:7400", **{"X-Forwarded-For": "1.2.3.4"})
    # Sin archivos ni comandos: solo las herramientas de pedidos
    assert seen[0].tools == [] and all(t.startswith("mcp__pedidos__") for t in seen[0].allowed_tools)
    msg = IncomingMessage.from_event(wa_event("hola", "A1"))
    turn = Turn("main", msg.remote_jid, msg.number, "Ana", [msg])
    assert await agent.reply(turn) is None
    ctx.settings.agent_allowed_numbers = f"{PHONE},573009998877"
    assert await agent.reply(turn) is None
    ctx.settings.agent_allowed_numbers = PHONE
    assert (await agent.reply(turn)).text == "Hola desde Claude"
