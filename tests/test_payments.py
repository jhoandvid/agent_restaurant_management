"""Pago anticipado: datos de pago, comprobantes y validación por el equipo."""

import base64
from types import SimpleNamespace as NS

import pytest

from agent_with_whatsapp import handlers, payments
from agent_with_whatsapp.evolution import WebhookEvent
from agent_with_whatsapp.payments import PersonalReceiptReader, ReceiptReader, load_reader
from agent_with_whatsapp.shop.models import CustomerData
from agent_with_whatsapp.shop.payments import Account, PaymentSettings, Reading, _same_account, _same_name
from test_inbox import inbox, say, whatsapp  # noqa: F401
from test_pipeline import CHAT, run_queue
from test_shop import ADMIN, PNG, order

PHONE = "573001112233"
ACCOUNTS = [Account(method="Nequi", number="300 555 4567", holder="Laura Gómez Pérez")]


def reading(**changes):
    return Reading(**{
        "is_receipt": True, "completed": True, "amount": 55000, "recipient_name": "Lau*** Góm***",
        "recipient_account": "***4567", "reference": "M1234567", "date": "", **changes,
    })


class Reader:
    mode = "api"

    def __init__(self):
        self.next = reading()

    async def read(self, mime, data):
        return self.next


@pytest.fixture
async def pay(inbox):  # noqa: F811
    await inbox.ctx.shop.payments.save_settings(PaymentSettings(enabled=True, accounts=ACCOUNTS))
    inbox.ctx.receipts = Reader()
    inbox.photo = PNG

    async def media(message_id, instance=None):
        return {"base64": base64.b64encode(inbox.photo).decode()}

    inbox.ctx.evolution.get_media_base64 = media
    return inbox


async def photo(pay, msg_id):
    await handlers.dispatch(WebhookEvent.model_validate({
        "event": "messages.upsert", "instance": "main",
        "data": {"key": {"remoteJid": CHAT, "fromMe": False, "id": msg_id}, "pushName": "Ana",
                 "message": {"imageMessage": {}}, "messageType": "imageMessage", "messageTimestamp": 1764160000},
    }), pay.ctx)
    await run_queue(pay.ctx)
    return pay.ctx.evolution.sent[-1]["text"]


async def whatsapp_order(pay):
    await pay.ctx.shop.customer_wrote(PHONE, "Ana", CustomerData(name="Ana Ruiz", address="Calle 1 # 2-3"))
    for i, text in enumerate(("2 hamburguesas y una limonada", "finalizar", "a domicilio", "sí", "confirmo")):
        await whatsapp(pay, text, f"O{i}")
    return pay.ctx.evolution.sent[-1]["text"]


async def staff_order(pay):
    return (await pay.staff.get("/api/admin/orders", headers=ADMIN)).json()["items"][0]


async def review(pay, o, **body):
    return await pay.staff.post(f"/api/admin/orders/{o['id']}/payment", json={"total": o["total"], **body}, headers=ADMIN)


async def test_whatsapp_from_confirmation_to_kitchen(pay):
    text = await whatsapp_order(pay)
    assert "$55.000" in text and "300 555 4567" in text and "Laura Gómez Pérez" in text and "comprobante" in text
    o = await staff_order(pay)
    assert (o["status"], o["payment"]) == ("por_pagar", "pendiente")
    summary = (await pay.staff.get("/api/admin/summary?since=2020-01-01T00:00:00Z", headers=ADMIN)).json()
    assert (summary["active"], summary["sales"], summary["payments"]) == (0, 0, 0)
    # Sin validar el pago no entra a cocina
    r = await pay.staff.patch(f"/api/admin/orders/{o['id']}", json={"status": "preparando"}, headers=ADMIN)
    assert r.status_code == 409
    # El comprobante no cuadra: se le dice qué
    pay.ctx.receipts.next = reading(amount=20000, recipient_name="Pedro Díaz", recipient_account="3009998888")
    text = await photo(pay, "P1")
    assert "$20.000" in text and "$55.000" in text and "Pedro Díaz" in text
    assert (await staff_order(pay))["payment"] == "rechazado"
    # El correcto: queda en revisión, nunca aprobado solo
    pay.photo, pay.ctx.receipts.next = PNG + b"2", reading()
    assert "coincide con tu pedido" in await photo(pay, "P2")
    o = await staff_order(pay)
    assert (o["status"], o["payment"]) == ("por_pagar", "en_revision")
    receipts = (await pay.staff.get(f"/api/admin/orders/{o['id']}/receipts", headers=ADMIN)).json()
    assert [bool(r["issues"]) for r in receipts] == [False, True]
    file = await pay.staff.get(f"/api/admin/receipts/{receipts[0]['id']}/file", headers=ADMIN)
    assert file.content == PNG + b"2" and (await pay.staff.get(f"/api/admin/receipts/{receipts[0]['id']}/file")).status_code == 401
    # Con el pago en revisión el cliente ya no lo cancela solo
    r = await review(pay, o, approved=True)
    assert r.json()["notified"] and (r.json()["order"]["status"], r.json()["order"]["payment"]) == ("nuevo", "validado")
    thanks = pay.ctx.evolution.sent[-1]
    assert thanks["number"] == CHAT and "Ana" in thanks["text"] and "pago" in thanks["text"] and "Calle 1 # 2-3" in thanks["text"]
    assert not await pay.ctx.handoff.is_active("main", CHAT)
    assert (await review(pay, o, approved=True)).status_code == 409  # dos clics no avisan dos veces
    r = await pay.staff.patch(f"/api/admin/orders/{o['id']}", json={"status": "preparando"}, headers=ADMIN)
    assert r.json()["status"] == "preparando"


async def test_staff_says_it_does_not_match(pay):
    await whatsapp_order(pay)
    o = await staff_order(pay)
    assert (await review(pay, o, approved=False)).status_code == 422
    assert (await review(pay, {**o, "total": 1}, approved=True)).status_code == 409
    assert (await review(pay, o, approved=False, reason="No vemos el dinero en la cuenta")).json()["notified"]
    assert "No vemos el dinero" in pay.ctx.evolution.sent[-1]["text"]
    await whatsapp(pay, "¿a qué cuenta pago?", "Q1")
    assert "300 555 4567" in pay.ctx.evolution.sent[-1]["text"]


async def test_web_receipt_and_reuse(pay):
    b, other = pay.browser(), pay.browser()
    o = (await b.post("/api/orders", json=order())).json()
    path = f"/api/orders/{o['id']}"
    assert o["status"] == "por_pagar" and (await b.get(f"{path}/payment")).json()["accounts"][0]["holder"] == "Laura Gómez Pérez"
    assert (await other.post(f"{path}/receipt", content=PNG)).status_code == 403
    assert (await b.post(f"{path}/receipt", content=b"<svg>")).status_code == 422
    # Editarlo antes de pagar cambia el valor; con el pago en revisión ya no se puede
    assert (await b.patch(path, json={"items": [{"product_id": 1, "quantity": 2}]})).json()["total"] == 48000
    pay.ctx.receipts.next = reading(amount=48000)
    assert (await b.post(f"{path}/receipt", content=PNG)).json()["state"] == "en_revision"
    for r in (await b.post(f"{path}/cancel"), await b.patch(path, json={"items": [{"product_id": 7, "quantity": 1}]})):
        assert r.status_code == 409 and "pago" in r.json()["detail"]["message"]
    r = await review(pay, {**o, "total": 48000}, approved=True)
    assert r.json()["notified"] and pay.ctx.evolution.sent == []
    assert "Ana" in (await b.get(f"{path}/payment")).json()["note"]
    assert (await b.get("/api/chat")).json()["messages"][-1]["role"] == "assistant"
    # La misma transferencia en otro pedido, aunque sea otra foto
    second = (await other.post("/api/orders", json=order(items=[{"product_id": 1, "quantity": 2}], expected_total=48000))).json()
    r = (await other.post(f"/api/orders/{second['id']}/receipt", content=PNG + b"otra")).json()
    assert r["state"] == "rechazado" and "otro pedido" in r["note"] and f"#{o['number']}" not in r["note"]


async def test_without_reader_a_person_compares(pay):
    pay.ctx.receipts = None
    await whatsapp_order(pay)
    assert "Alguien del equipo lo revisa" in await photo(pay, "P1")
    assert (await staff_order(pay))["payment"] == "en_revision"


async def test_photo_that_is_not_a_receipt_and_broken_download(pay):
    await whatsapp_order(pay)
    pay.ctx.receipts.next = reading(is_receipt=False)
    assert "no parece un comprobante" in await photo(pay, "P1")

    async def down(*a, **kw):
        return {}

    pay.ctx.evolution.get_media_base64 = down
    assert "otra vez" in await photo(pay, "P2")
    assert (await staff_order(pay))["payment"] == "pendiente"


async def test_web_chat_sends_payment_data(pay):
    b = pay.browser()
    cart = {"1": 1}
    for text in ("finalizar pedido", "recoger", "Ana Ruiz", "3001112233", "confirmar pedido"):
        r = (await b.post("/api/chat", json={"text": text, "cart": cart})).json()
    assert r["order"]["status"] == "por_pagar" and "300 555 4567" in r["text"] and "Enviar comprobante" in r["text"]
    # El chat muestra el botón mientras falte el comprobante, y la conversación queda completa
    oid = r["order"]["id"]
    assert r["receipt_for"] == {"order_id": oid, "number": 1}
    assert "300 555 4567" in (await say(b, "datos para la transferencia"))["text"]
    pay.ctx.receipts.next = reading(amount=24000)
    note = (await b.post(f"/api/orders/{oid}/receipt", content=PNG)).json()["note"]
    chat = (await b.get("/api/chat")).json()
    assert chat["receipt_for"] is None
    assert [m["text"] for m in chat["messages"][-2:]] == ["📎 Comprobante del pedido #1", note]
    assert (await review(pay, await staff_order(pay), approved=False, reason="No llegó")).status_code == 200
    chat = (await b.get("/api/chat")).json()
    assert chat["receipt_for"] and "No llegó" in chat["messages"][-1]["text"]


async def test_settings_and_disabled(pay):
    url = "/api/admin/payment-settings"
    assert (await pay.staff.get(url)).status_code == 401
    assert (await pay.staff.put(url, json={"enabled": True, "accounts": []}, headers=ADMIN)).status_code == 422
    assert (await pay.staff.put(url, json={"enabled": False, "accounts": []}, headers=ADMIN)).status_code == 204
    o = (await pay.browser().post("/api/orders", json=order())).json()
    assert (o["status"], o["payment"]) == ("nuevo", "")


@pytest.mark.parametrize(("seen", "expected", "result"), [
    ("***4567", "300 555 4567", True), ("300-555-4567", "3005554567", True), ("+57 300 555 4567", "3005554567", True),
    ("3009998888", "3005554567", False), ("***8888", "3005554567", False), ("", "3005554567", None), ("**67", "3005554567", None),
    ("4567", "3005554567", True), ("8888", "3005554567", False), ("@laura123", "@laura123", True),
])
def test_same_account(seen, expected, result):
    assert _same_account(seen, expected) is result


@pytest.mark.parametrize(("seen", "result"), [
    ("LAURA GOMEZ", True), ("Lau*** Góm***", True), ("Laura Díaz", False), ("Pedro Pérez", False), ("", None), ("L***", None),
])
def test_same_name(seen, result):
    assert _same_name(seen, "Laura Gómez Pérez") is result


async def test_reader_request_and_failure(settings):
    settings.anthropic_api_key = "test"
    reader, calls = ReceiptReader(settings), []

    async def create(**kw):
        calls.append(kw)
        return NS(stop_reason="end_turn", content=[NS(type="text", text=reading().model_dump_json())])

    reader.client = NS(beta=NS(messages=NS(create=create)))
    assert (await reader.read("application/pdf", b"%PDF-1")).amount == 55000
    assert calls[0]["messages"][0]["content"][0]["type"] == "document"

    async def down(**kw):
        raise RuntimeError

    reader.client = NS(beta=NS(messages=NS(create=down)))
    assert await reader.read("image/png", PNG) is None


async def test_personal_reader_only_reads_for_its_owner(pay):
    pay.ctx.receipts.mode = "personal"
    pay.ctx.receipts.next = reading(amount=1)  # si lo lee, no coincide
    await whatsapp_order(pay)
    pay.ctx.settings.agent_allowed_numbers = f"{PHONE},573009998877"
    assert "Alguien del equipo lo revisa" in await photo(pay, "P1")
    pay.ctx.settings.agent_allowed_numbers = PHONE
    assert "no me cuadra" in await photo(pay, "P2")
    # Web: el navegador de prueba no es localhost
    b = pay.browser()
    path = f"/api/orders/{(await b.post('/api/orders', json=order())).json()['id']}/receipt"
    assert (await b.post(path, content=PNG + b"3")).json()["state"] == "en_revision"
    assert (await b.post(path, content=PNG + b"3", headers={"host": "localhost"})).json()["state"] == "rechazado"


async def test_personal_reader_request(settings, monkeypatch):
    assert load_reader(settings) is None
    settings.claude_code_oauth_token = "x"
    reader, seen = load_reader(settings), []
    assert isinstance(reader, PersonalReceiptReader)

    async def query(*, prompt, options):
        seen.append((options, [m async for m in prompt]))
        yield payments.ResultMessage("success", 1, 1, False, 1, "s", structured_output=reading().model_dump())

    monkeypatch.setattr(payments, "query", query)
    assert (await reader.read("image/png", PNG)).amount == 55000
    options, messages = seen[0]
    assert options.tools == [] and options.setting_sources == [] and messages[0]["message"]["content"][0]["type"] == "image"
    settings.anthropic_api_key = "test"
    assert isinstance(load_reader(settings), ReceiptReader)
    await reader.close()
