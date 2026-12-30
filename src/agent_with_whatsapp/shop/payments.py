"""Pago anticipado: cuentas del restaurante, comprobantes y su validación.

Con el pago activo un pedido nace `por_pagar` y solo entra a cocina (`nuevo`) cuando una persona confirma que el dinero
llegó. Lo que se lee del comprobante es una ayuda: una captura se puede falsificar, así que nunca aprueba un pago.
"""

import hashlib
import json
import re
import unicodedata
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, Field

from .models import Order, PaymentState, _Input

UNPAID = ("pendiente", "en_revision", "rechazado")

SCHEMA = """
CREATE TABLE IF NOT EXISTS shop_settings (key TEXT PRIMARY KEY, data JSONB NOT NULL);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS payment TEXT NOT NULL DEFAULT '';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS payment_note TEXT NOT NULL DEFAULT '';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS chat_instance TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS chat_id TEXT;
CREATE TABLE IF NOT EXISTS payment_receipts (
    id         BIGSERIAL PRIMARY KEY,
    order_id   TEXT        NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
    mime       TEXT        NOT NULL,
    data       BYTEA       NOT NULL,
    sha256     TEXT        NOT NULL,
    reference  TEXT        NOT NULL DEFAULT '',
    reading    JSONB,
    issues     JSONB       NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (order_id, sha256)
);
CREATE INDEX IF NOT EXISTS payment_receipts_sha_idx ON payment_receipts (sha256);
CREATE INDEX IF NOT EXISTS payment_receipts_reference_idx ON payment_receipts (reference) WHERE reference <> '';
"""

Short = Annotated[str, Field(min_length=1, max_length=80)]


class Account(_Input):
    method: Short  # Nequi, Bancolombia ahorros, Llave…
    number: Short
    holder: Short  # a nombre de quién


class PaymentSettings(_Input):
    enabled: bool = False
    accounts: list[Account] = Field(default_factory=list, max_length=6)
    instructions: str = Field(default="", max_length=300)

    @property
    def active(self) -> bool:
        return self.enabled and bool(self.accounts)


class Reading(BaseModel):
    """Lo que se alcanza a leer en el comprobante. Vacío o 0 = no se ve."""

    is_receipt: bool
    completed: bool  # False si dice pendiente, rechazada o programada
    amount: int
    recipient_name: str
    recipient_account: str
    reference: str
    date: str


class Receipt(BaseModel):
    id: int
    mime: str
    reading: Reading | None  # None: no se leyó automáticamente
    issues: list[str]
    created_at: datetime


class Issue(BaseModel):
    staff: str
    customer: str


def money(value: int) -> str:
    return "$" + f"{value:,}".replace(",", ".")


def first_name(order: Order) -> str:
    return order.customer_name.split()[0].capitalize() if order.customer_name.split() else ""


# ---------------- Comparación con lo que se espera ----------------
def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


def _same_account(seen: str, expected: str) -> bool | None:
    """None: no se ve lo suficiente. Los bancos suelen tapar el número y dejar solo el final (****4567)."""
    seen, expected = (re.sub(r"[\s().+-]", "", _plain(v)) for v in (seen, expected))
    tail = re.search(r"[a-z0-9@]*$", seen)[0]  # type: ignore[index]
    if len(tail) < 4:
        return None
    if tail != seen or len(tail) < 7:  # venía tapado o solo se ve el final
        return expected.endswith(tail)
    return seen == expected or (seen.isdecimal() and expected.isdecimal() and seen == f"57{expected}")


def _same_name(seen: str, expected: str) -> bool | None:
    """Acepta nombres tapados ("Jho*** Roj***") o incompletos, pero deben coincidir dos palabras (o la única que haya)."""
    words = [w for w in re.findall(r"[a-z]+\**", _plain(seen)) if len(w.rstrip("*")) >= 2]
    names = re.findall(r"[a-z]{2,}", _plain(expected))
    if not words or not names:
        return None
    hits = {n for n in names for w in words if (n.startswith(w.rstrip("*")) if w.endswith("*") else n == w)}
    return len(hits) >= min(2, len(names))


def check(reading: Reading, order: Order, settings: PaymentSettings) -> list[Issue]:
    issues = []
    if not reading.completed:
        issues.append(Issue(
            staff="La transferencia no aparece como completada.", customer="La transferencia todavía no aparece como completada.",
        ))
    if reading.amount <= 0:
        issues.append(Issue(staff="No se ve el valor.", customer="No alcanzo a ver el valor que enviaste."))
    elif reading.amount != order.total:
        issues.append(Issue(
            staff=f"El valor es {money(reading.amount)} y el pedido es de {money(order.total)}.",
            customer=f"El comprobante es por {money(reading.amount)} y tu pedido es de {money(order.total)}.",
        ))
    results = []
    for account in settings.accounts:
        number, name = _same_account(reading.recipient_account, account.number), _same_name(reading.recipient_name, account.holder)
        # El número manda: el mismo nombre con otra cuenta no es la cuenta del restaurante
        results.append(number if number is not None else name)
    if True not in results:
        if all(r is None for r in results):
            issues.append(Issue(staff="No se ve quién recibe.", customer="No alcanzo a ver a quién le llegó el dinero."))
        else:
            seen = " ".join(filter(None, (reading.recipient_name, reading.recipient_account)))[:120]
            issues.append(Issue(
                staff=f"Quien recibe no coincide: {seen}.", customer=f"El dinero aparece enviado a {seen}, que no es nuestra cuenta.",
            ))
    return issues


# ---------------- Lo que lee el cliente ----------------
def payment_text(order: Order, settings: PaymentSettings, web: bool) -> str:
    """Los datos los escribe el código: ningún agente puede cambiar una cuenta ni el valor."""
    if not settings.accounts:
        return f"Para confirmar tu pedido #{order.number} falta el pago de {money(order.total)}. El equipo te pasa los datos por aquí."
    accounts = "\n\n".join(f"{a.method}: {a.number}\nA nombre de {a.holder}" for a in settings.accounts)
    many = "a cualquiera de estas cuentas" if len(settings.accounts) > 1 else "a esta cuenta"
    send = "toca “Enviar comprobante” aquí abajo y súbeme la foto o captura" if web else "envíame por aquí la foto o captura"
    extra = f"\n\n{settings.instructions}" if settings.instructions else ""
    return (
        f"Para confirmar tu pedido #{order.number}, transfiere {money(order.total)} {many}:\n\n{accounts}{extra}\n\n"
        f"Cuando lo hagas, {send} del comprobante. Apenas confirmemos el pago, empezamos con tu pedido."
    )


def received_text(order: Order, reading: Reading | None, issues: list[Issue]) -> str:
    name = first_name(order)
    if issues:
        detail = "\n".join(f"• {i.customer}" for i in issues)
        return (
            f"{name}, miré tu comprobante del pedido #{order.number} y hay algo que no me cuadra:\n{detail}\n\n"
            "¿Lo revisas y me envías el correcto? Si crees que está bien, escribe “asesor” y lo mira una persona del equipo."
        )
    if reading:
        return (
            f"¡Gracias, {name}! Recibí tu comprobante por {money(reading.amount)} y coincide con tu pedido #{order.number}. "
            "Ahora alguien del equipo confirma que el dinero llegó y te aviso por aquí."
        )
    return (
        f"¡Gracias, {name}! Ya tengo tu comprobante del pedido #{order.number}. Alguien del equipo lo revisa y te aviso "
        "apenas confirme que llegó."
    )


def approved_text(order: Order) -> str:
    """Varias formas de decirlo, para que quien pide seguido no reciba siempre el mismo texto."""
    name = first_name(order)
    where = f"Te lo llevamos a {order.address}." if order.delivery == "domicilio" else "Te avisamos cuando puedas pasar a recogerlo."
    options = (
        f"¡{name}, ya nos llegó tu pago! Muchas gracias 🙌 Tu pedido #{order.number} quedó confirmado y ya se lo pasamos a la cocina. {where}",
        f"Listo, {name}, pago recibido. Gracias por la confianza 😊 Ya quedó en firme tu pedido #{order.number}. {where} "
        "Cualquier cosa, escríbenos por aquí.",
        f"¡Gracias, {name}! Confirmamos tu pago y tu pedido #{order.number} ya está en lista para prepararse. {where} "
        "Esperamos que lo disfrutes mucho 🧡",
    )
    return options[order.number % len(options)]


def rejected_text(order: Order, reason: str) -> str:
    return (
        f"Hola, {first_name(order)}. Revisamos el pago de tu pedido #{order.number} y todavía no lo podemos confirmar: {reason}\n\n"
        "¿Lo miras y nos envías el comprobante correcto? Si crees que es un error nuestro, escribe “asesor” y lo revisamos contigo."
    )


# ---------------- Almacenamiento ----------------
Chat = tuple[str, str]  # (instancia, id del chat) por donde avisarle al cliente


class Payments(Protocol):
    async def settings(self) -> PaymentSettings: ...
    async def save_settings(self, settings: PaymentSettings) -> None: ...
    async def chat(self, order_id: str) -> Chat | None: ...
    async def add_receipt(
        self, order_id: str, mime: str, data: bytes, reading: Reading | None, issues: list[Issue], note: str, chat: Chat | None
    ) -> Order | None: ...
    async def receipts(self, order_id: str) -> list[Receipt]: ...
    async def file(self, receipt_id: int) -> tuple[str, bytes] | None: ...
    async def used_in(self, order_id: str, data: bytes, reference: str) -> int | None: ...
    async def review(self, order_id: str, total: int, approved: bool, note: str) -> Order | None: ...


def _reference(reading: Reading | None) -> str:
    """Muy corta no identifica una transferencia."""
    found = re.sub(r"[^a-z0-9]", "", _plain(reading.reference)) if reading else ""
    return found if len(found) >= 5 else ""


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _state(issues: list[Issue]) -> PaymentState:
    return "rechazado" if issues else "en_revision"


class PostgresPayments:
    def __init__(self, pool: Any, to_order: Any) -> None:
        self.pool = pool
        self._order = to_order

    async def settings(self) -> PaymentSettings:
        data = await self.pool.fetchval("SELECT data FROM shop_settings WHERE key = 'payments'")
        return PaymentSettings.model_validate_json(data) if data else PaymentSettings()

    async def save_settings(self, settings: PaymentSettings) -> None:
        await self.pool.execute(
            "INSERT INTO shop_settings (key, data) VALUES ('payments', $1::jsonb) "
            "ON CONFLICT (key) DO UPDATE SET data = excluded.data",
            settings.model_dump_json(),
        )

    async def chat(self, order_id: str) -> Chat | None:
        row = await self.pool.fetchrow("SELECT chat_instance, chat_id FROM orders WHERE id = $1", order_id)
        return (row["chat_instance"], row["chat_id"]) if row and row["chat_id"] else None

    async def add_receipt(
        self, order_id: str, mime: str, data: bytes, reading: Reading | None, issues: list[Issue], note: str, chat: Chat | None
    ) -> Order | None:
        """None si el pedido ya no espera un pago. El mismo archivo dos veces no se repite."""
        instance, chat_id = chat or (None, None)
        async with self.pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                "UPDATE orders SET payment = $2, payment_note = $3, chat_instance = coalesce($4, chat_instance), "
                "chat_id = coalesce($5, chat_id) WHERE id = $1 AND status = 'por_pagar' RETURNING *",
                order_id, _state(issues), note, instance, chat_id,
            )
            if row is None:
                return None
            await conn.execute(
                "INSERT INTO payment_receipts (order_id, mime, data, sha256, reference, reading, issues) "
                "VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7::jsonb) ON CONFLICT (order_id, sha256) DO UPDATE SET "
                "reference = excluded.reference, reading = excluded.reading, issues = excluded.issues, created_at = now()",
                order_id, mime, data, _digest(data), _reference(reading), reading.model_dump_json() if reading else None,
                json.dumps([i.staff for i in issues]),
            )
        return self._order(row)

    async def receipts(self, order_id: str) -> list[Receipt]:
        rows = await self.pool.fetch(
            "SELECT id, mime, reading, issues, created_at FROM payment_receipts WHERE order_id = $1 ORDER BY created_at DESC",
            order_id,
        )
        return [
            Receipt(**{**r, "reading": json.loads(r["reading"]) if r["reading"] else None, "issues": json.loads(r["issues"])})
            for r in rows
        ]

    async def file(self, receipt_id: int) -> tuple[str, bytes] | None:
        row = await self.pool.fetchrow("SELECT mime, data FROM payment_receipts WHERE id = $1", receipt_id)
        return (row["mime"], row["data"]) if row else None

    async def used_in(self, order_id: str, data: bytes, reference: str) -> int | None:
        """Número de otro pedido, no cancelado, donde ya se usó este comprobante."""
        return await self.pool.fetchval(
            "SELECT o.number FROM payment_receipts r JOIN orders o ON o.id = r.order_id WHERE r.order_id <> $1 "
            "AND o.status <> 'cancelado' AND (r.sha256 = $2 OR ($3 <> '' AND r.reference = $3)) LIMIT 1",
            order_id, _digest(data), reference,
        )

    async def review(self, order_id: str, total: int, approved: bool, note: str) -> Order | None:
        """None si ya no espera un pago o si el total no es el que vio quien lo revisa."""
        row = await self.pool.fetchrow(
            "UPDATE orders SET status = $3, payment = $4, payment_note = $5 "
            "WHERE id = $1 AND status = 'por_pagar' AND total = $2 RETURNING *",
            order_id, total, "nuevo" if approved else "por_pagar", "validado" if approved else "rechazado", note,
        )
        return self._order(row) if row else None


class MemoryPayments:
    """Para pruebas o si no hay DATABASE_URL. `orders` es el mismo diccionario que usa MemoryShop."""

    def __init__(self, orders: dict[str, Order]) -> None:
        self._orders = orders
        self._settings = PaymentSettings()
        self.chats: dict[str, Chat] = {}
        self._receipts: dict[int, tuple[str, str, str, bytes, Receipt]] = {}  # id -> (pedido, sha, referencia, archivo, datos)

    async def settings(self) -> PaymentSettings:
        return self._settings

    async def save_settings(self, settings: PaymentSettings) -> None:
        self._settings = settings

    async def chat(self, order_id: str) -> Chat | None:
        return self.chats.get(order_id)

    def _update(self, order_id: str, changes: Mapping[str, Any]) -> Order:
        self._orders[order_id] = self._orders[order_id].model_copy(update=changes)
        return self._orders[order_id]

    async def add_receipt(
        self, order_id: str, mime: str, data: bytes, reading: Reading | None, issues: list[Issue], note: str, chat: Chat | None
    ) -> Order | None:
        order = self._orders.get(order_id)
        if order is None or order.status != "por_pagar":
            return None
        if chat:
            self.chats[order_id] = chat
        sha = _digest(data)
        rid = next((i for i, r in self._receipts.items() if r[:2] == (order_id, sha)), len(self._receipts) + 1)
        receipt = Receipt(id=rid, mime=mime, reading=reading, issues=[i.staff for i in issues], created_at=datetime.now(UTC))
        self._receipts[rid] = (order_id, sha, _reference(reading), data, receipt)
        return self._update(order_id, {"payment": _state(issues), "payment_note": note})

    async def receipts(self, order_id: str) -> list[Receipt]:
        found = [r[4] for r in self._receipts.values() if r[0] == order_id]
        return sorted(found, key=lambda r: r.created_at, reverse=True)

    async def file(self, receipt_id: int) -> tuple[str, bytes] | None:
        found = self._receipts.get(receipt_id)
        return (found[4].mime, found[3]) if found else None

    async def used_in(self, order_id: str, data: bytes, reference: str) -> int | None:
        for other, sha, ref, _, _ in self._receipts.values():
            if other != order_id and self._orders[other].status != "cancelado" and (
                sha == _digest(data) or (reference and ref == reference)
            ):
                return self._orders[other].number
        return None

    async def review(self, order_id: str, total: int, approved: bool, note: str) -> Order | None:
        order = self._orders.get(order_id)
        if order is None or order.status != "por_pagar" or order.total != total:
            return None
        status: Literal["nuevo", "por_pagar"] = "nuevo" if approved else "por_pagar"
        return self._update(order_id, {"status": status, "payment": "validado" if approved else "rechazado", "payment_note": note})


async def find_reuse(payments: Payments, order: Order, data: bytes, reading: Reading | None) -> Issue | None:
    number = await payments.used_in(order.id, data, _reference(reading))
    if number is None:
        return None
    return Issue(staff=f"Este comprobante ya se usó en el pedido #{number}.", customer="Ese comprobante ya se usó en otro pedido.")
