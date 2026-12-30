"""Telegram con una Bot API falsa: sin red."""

import asyncio
import json

import httpx
import pytest

from agent_with_whatsapp import handlers
from agent_with_whatsapp.agents.personal import is_owner
from agent_with_whatsapp.channels import TELEGRAM
from agent_with_whatsapp.shop import OrderFilter
from agent_with_whatsapp.telegram import MAX_TEXT, TelegramClient, parse, poll, split_text
from test_inbox import attention, inbox, listing, url  # noqa: F401
from test_payments import ACCOUNTS
from agent_with_whatsapp.shop.payments import PaymentSettings
from test_pipeline import run_queue
from test_shop import ADMIN

TOKEN = "123:secreto"
JPG = b"\xff\xd8\xff" + b"0" * 50


class Api:
    def __init__(self):
        self.calls, self.updates, self.fail = [], [], {}

    async def __call__(self, request):
        await asyncio.sleep(0.001)  # como la red: cede el turno
        if request.url.path.startswith("/file/"):
            return httpx.Response(200, content=JPG)
        method = request.url.path.rsplit("/", 1)[1]
        multipart = b"multipart" in request.headers.get("content-type", "").encode()
        self.calls.append((method, request.content if multipart else json.loads(request.content)))
        if method in self.fail:
            code, text = self.fail[method]
            return httpx.Response(code, json={"ok": False, "error_code": code, "description": text})
        result = {
            "getMe": {"username": "demo_bot"}, "getFile": {"file_path": "photos/1.jpg"},
            "getUpdates": self.updates.pop(0) if method == "getUpdates" and self.updates else [],
            "sendMessage": {"chat": {"id": 77}, "message_id": 900 + len(self.calls)},
            "sendDocument": {"chat": {"id": 77}, "message_id": 900 + len(self.calls)},
        }.get(method, True)
        return httpx.Response(200, json={"ok": True, "result": result})

    def sent(self):
        return [body for method, body in self.calls if method == "sendMessage"]


@pytest.fixture
async def tg(inbox):  # noqa: F811
    inbox.api = Api()
    inbox.ctx.telegram = TelegramClient(TOKEN, httpx.MockTransport(inbox.api))
    yield inbox
    await inbox.ctx.telegram.close()


def update(text=None, mid=1, chat="private", **extra):
    message = {
        "message_id": mid, "date": 1764160000, "chat": {"id": 77, "type": chat}, "from": {"id": 77, "first_name": "Ana"}, **extra,
    }
    return {"update_id": 1000 + mid, "message": message | ({"text": text} if text else {})}


async def write(tg, *texts, start=1):
    for i, text in enumerate(texts, start=start):
        await handlers.receive(parse(update(text, i)), tg.ctx)
        await run_queue(tg.ctx)


async def test_whole_order_with_buttons(tg):
    await write(tg, "/start", "2 hamburguesas y una limonada", "Finalizar pedido", "Domicilio", "Calle 10 # 5-20", "Ana Ruiz", "300 111 2233")
    sent = tg.api.sent()
    assert sent[0]["text"].startswith("¡Hola") and sent[0]["chat_id"] == "77"
    assert [b["text"] for row in sent[2]["reply_markup"]["keyboard"] for b in row] == ["Domicilio", "Recoger en el local"]
    assert sent[4]["reply_markup"] == {"remove_keyboard": True} and not any("Puedes responder" in s["text"] for s in sent)
    assert "número de celular" in sent[5]["text"]
    await write(tg, "Confirmar pedido", start=20)
    order = (await tg.ctx.shop.orders(OrderFilter())).items[0]
    assert (order.phone, order.address, order.total) == ("573001112233", "Calle 10 # 5-20", 55000)
    c = (await listing(tg))["items"][0]
    assert (c["channel"], c["name"], c["phone"]) == ("telegram", "Ana Ruiz", "573001112233")
    assert (await tg.staff.get(url(c), headers=ADMIN)).json()["orders"][0]["number"] == order.number
    assert not tg.ctx.evolution.sent


async def test_a_typed_phone_reveals_nothing(tg):
    await tg.ctx.shop.update_customer("573001112233", {})
    await tg.ctx.shop.customer_wrote("573001112233", "Otra", handlers.extract_customer("me llamo Otra Persona, vivo en la calle 9 # 9-99"))
    await write(tg, "una limonada", "finalizar pedido", "domicilio")
    assert "calle 9" not in tg.api.sent()[-1]["text"].lower()


async def test_team_answers_from_the_panel(tg):
    await write(tg, "/asesor")
    assert await attention(tg) == 1
    c = (await listing(tg))["items"][0]
    assert (await tg.staff.post(url(c, "/messages"), json={"text": "Hola, soy Laura"}, headers=ADMIN)).status_code == 204
    assert tg.api.sent()[-1]["text"] == "Hola, soy Laura"
    before = len(tg.api.sent())
    await write(tg, "gracias Laura", start=30)
    assert len(tg.api.sent()) == before  # la atiende una persona
    tg.api.fail["sendMessage"] = (403, "bot was blocked by the user")
    r = await tg.staff.post(url(c, "/messages"), json={"text": "¿Sigues ahí?"}, headers=ADMIN)
    assert r.status_code == 502 and "Telegram" in r.json()["detail"]


async def test_menu_pdf_and_its_text_travel_together(tg, monkeypatch):
    monkeypatch.setattr("agent_with_whatsapp.pipeline.menu_pdf_base64", lambda: "JVBERi0=")
    await write(tg, "/carta")
    body = next(b for m, b in tg.api.calls if m == "sendDocument")
    assert b"Carta.pdf" in body and "Aquí va la carta".encode() in body and not tg.api.sent()


async def test_receipt_photo_and_the_panel_can_open_it(tg):
    await tg.ctx.shop.payments.save_settings(PaymentSettings(enabled=True, accounts=ACCOUNTS))
    await write(tg, "una limonada", "finalizar", "recoger", "Ana", "3001112233", "confirmo")
    assert "300 555 4567" in tg.api.sent()[-1]["text"]
    photo = parse(update(mid=50, photo=[{"file_id": "chica"}, {"file_id": "Grande_1-x"}]))
    assert photo.message_type == "imageMessage" and photo.message_id == "77:50:Grande_1-x"
    await handlers.receive(photo, tg.ctx)
    await run_queue(tg.ctx)
    order = (await tg.ctx.shop.orders(OrderFilter())).items[0]
    assert order.payment == "en_revision" and ("getFile", {"file_id": "Grande_1-x"}) in tg.api.calls
    c = (await listing(tg))["items"][0]
    file = next(m["file"] for m in (await tg.staff.get(url(c), headers=ADMIN)).json()["messages"] if m["file"])
    r = await tg.staff.get(url(c, "/file"), params={"id": file}, headers=ADMIN)
    assert (r.content, r.headers["content-type"], r.headers["x-content-type-options"]) == (JPG, "image/jpeg", "nosniff")
    assert (await tg.staff.get(url(c, "/file"), params={"id": "77:1:otro"}, headers=ADMIN)).status_code == 404
    assert (await tg.staff.get(url(c, "/file"), params={"id": file})).status_code == 401


async def test_only_allowed_people(tg):
    tg.ctx.settings.telegram_allowed_ids = "5, 6"
    await write(tg, "hola")
    assert not tg.api.calls and not await tg.ctx.store.chats()
    tg.ctx.settings.telegram_allowed_ids = "77"
    tg.ctx.settings.agent_allowed_numbers = "573009998877"  # la lista de WhatsApp no afecta a Telegram
    await write(tg, "hola", start=2)
    assert len(tg.api.sent()) == 1
    assert is_owner(tg.ctx.settings, TELEGRAM, "77") and not is_owner(tg.ctx.settings, "main", "77")


def test_what_is_a_message():
    assert parse(update("hola", chat="group")) is None and parse({"update_id": 1}) is None
    assert parse(update(mid=2)) is None and parse(update("hola")).phone is None
    assert parse(update("/start promo")).text == "hola" and parse(update("/otro")).text == "/otro"
    assert parse(update(voice={"file_id": "v"})).message_type == "audioMessage"
    own, other = ({"phone_number": "+573001112233", "user_id": i} for i in (77, 8))
    assert parse(update(contact=own)).text == "573001112233" and parse(update(contact=other)).text is None


def test_long_texts_are_split():
    parts = split_text("línea\n" * 1500)
    assert len(parts) == 3 and all(0 < len(p) <= MAX_TEXT for p in parts) and split_text("x" * 5000)[1] == "x" * 904


async def test_polling_confirms_updates_and_ignores_repeated_ones(tg):
    tg.api.updates = [[update("hola", 1)], [update("hola", 1), update("adiós", 2)]]
    task = asyncio.create_task(poll(tg.ctx, tg.ctx.telegram))
    async with asyncio.timeout(3):
        while sum(m == "getUpdates" for m, _ in tg.api.calls) < 3:
            await asyncio.sleep(0.001)
    task.cancel()
    assert [b["offset"] for m, b in tg.api.calls if m == "getUpdates"][:3] == [0, 1002, 1003]
    r = (await tg.staff.get("/api/admin/telegram", headers=ADMIN)).json()
    assert r == {"state": "open", "username": "demo_bot", "problem": ""}
    await run_queue(tg.ctx)
    history = await tg.ctx.store.history(TELEGRAM, "77@telegram", 10)
    assert [h.content for h in history if h.role == "user"] == ["hola", "adiós"]


async def test_wrong_token_is_reported_without_leaking_it(tg, caplog):
    tg.api.fail["getMe"] = (401, "Unauthorized")
    await asyncio.wait_for(poll(tg.ctx, tg.ctx.telegram), 2)
    r = (await tg.staff.get("/api/admin/telegram", headers=ADMIN)).json()
    assert r["state"] == "error" and "TELEGRAM_BOT_TOKEN" in r["problem"] and "secreto" not in caplog.text + r["problem"]
