"""Productos y pedidos: Postgres en uso normal, memoria para pruebas."""

import json
import re
import uuid
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any, Protocol

import asyncpg

from .inventory import Inventory, MemoryInventory, PostgresInventory
from .models import (
    BotSettings, Customer, CustomerData, CustomerFilter, CustomerPage, Order, OrderFilter, OrderIn, OrderLine, OrderLineIn, OrderPage, OrderStatus,
    PaymentState,
    Product, ProductIn, Summary, order_total,
)
from .payments import SCHEMA as PAYMENTS_SCHEMA, UNPAID, Chat, MemoryPayments, Payments, PaymentSettings, PostgresPayments
from .seed import DEMO_PRODUCTS

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT        NOT NULL,
    description TEXT        NOT NULL DEFAULT '',
    price       INTEGER     NOT NULL CHECK (price >= 0),
    category    TEXT        NOT NULL,
    image_url   TEXT,
    available   BOOLEAN     NOT NULL DEFAULT true
);
CREATE TABLE IF NOT EXISTS product_images (
    product_id BIGINT PRIMARY KEY REFERENCES products (id) ON DELETE CASCADE,
    mime       TEXT  NOT NULL,
    data       BYTEA NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    number        BIGSERIAL PRIMARY KEY,
    id            TEXT        NOT NULL UNIQUE,
    status        TEXT        NOT NULL DEFAULT 'nuevo',
    customer_name TEXT        NOT NULL,
    phone         TEXT        NOT NULL,
    delivery      TEXT        NOT NULL,
    address       TEXT        NOT NULL DEFAULT '',
    notes         TEXT        NOT NULL DEFAULT '',
    items         JSONB       NOT NULL,
    total         BIGINT      NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS orders_created_idx ON orders (created_at);
CREATE INDEX IF NOT EXISTS orders_phone_idx ON orders (phone);
CREATE TABLE IF NOT EXISTS customers (
    phone           TEXT PRIMARY KEY,
    name            TEXT        NOT NULL DEFAULT '',
    address         TEXT        NOT NULL DEFAULT '',
    whatsapp_name   TEXT        NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_message_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS chat_state (
    key        TEXT PRIMARY KEY,
    data       JSONB       NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""

# El historial sale de orders por teléfono: no se guardan totales que puedan desactualizarse
CUSTOMERS = """
SELECT c.*, count(o.id) FILTER (WHERE o.status NOT IN ('cancelado', 'por_pagar')) AS orders,
    coalesce(sum(o.total) FILTER (WHERE o.status NOT IN ('cancelado', 'por_pagar')), 0)::bigint AS spent,
    max(o.created_at) AS last_order_at
FROM customers c LEFT JOIN orders o ON o.phone = c.phone
"""

CUSTOMER_COLUMNS = ("name", "address")
PRODUCT_COLUMNS = ("name", "description", "price", "category", "image_url", "available")


class ProductsUnavailable(Exception):
    def __init__(self, product_ids: list[int]) -> None:
        super().__init__(product_ids)
        self.product_ids = product_ids


class TotalChanged(Exception):
    """El total que vio el cliente no es el de la carta: cambió un precio o alguien alteró la solicitud."""

    def __init__(self, total: int) -> None:
        super().__init__(total)
        self.total = total


class ShopStore(Protocol):
    @property
    def inventory(self) -> Inventory: ...
    @property
    def payments(self) -> Payments: ...
    async def bot_settings(self) -> BotSettings: ...
    async def save_bot_settings(self, settings: BotSettings) -> None: ...
    async def products(self, only_available: bool = False) -> list[Product]: ...
    async def add_product(self, data: ProductIn) -> Product: ...
    async def update_product(self, product_id: int, changes: dict[str, Any]) -> Product | None: ...
    async def delete_product(self, product_id: int) -> bool: ...
    async def set_image(self, product_id: int, mime: str, data: bytes) -> Product | None: ...
    async def image(self, product_id: int) -> tuple[str, bytes] | None: ...
    async def create_order(self, data: OrderIn, chat: Chat | None = None) -> Order: ...
    async def orders(self, filters: OrderFilter) -> OrderPage: ...
    async def summary(self, since: datetime) -> Summary: ...
    async def order(self, order_id: str) -> Order | None: ...
    async def set_status(
        self, order_id: str, status: OrderStatus, by_customer: bool = False
    ) -> Order | None: ...
    async def edit_order(self, order_id: str, items: list[OrderLineIn]) -> Order | None: ...
    async def customer_wrote(self, phone: str, whatsapp_name: str, data: CustomerData) -> None: ...
    async def update_customer(self, phone: str, changes: dict[str, str]) -> Customer | None: ...
    async def customer(self, phone: str) -> Customer | None: ...
    async def customers(self, filters: CustomerFilter) -> CustomerPage: ...
    async def chat_state(self, key: str) -> dict[str, Any] | None: ...
    async def save_chat_state(self, key: str, data: dict[str, Any]) -> None: ...
    async def delete_chat_state(self, key: str) -> None: ...


def _priced(data: OrderIn, products: Iterable[Product]) -> tuple[list[OrderLine], int]:
    """(líneas, total). El precio sale siempre de la carta, nunca de lo que envía el cliente."""
    by_id = {p.id: p for p in products if p.available}
    quantities: dict[int, int] = {}
    for item in data.items:
        quantities[item.product_id] = quantities.get(item.product_id, 0) + item.quantity
    if missing := [pid for pid in quantities if pid not in by_id]:
        raise ProductsUnavailable(missing)
    lines = [
        OrderLine(product_id=pid, name=by_id[pid].name, price=by_id[pid].price, quantity=qty)
        for pid, qty in quantities.items()
    ]
    total = order_total(lines)
    if total != data.expected_total:
        raise TotalChanged(total)
    return lines, total


def _start(total: int, settings: PaymentSettings) -> tuple[OrderStatus, PaymentState]:
    return ("por_pagar", "pendiente") if settings.active and total else ("nuevo", "")


def _edited(old: list[OrderLine], items: list[OrderLineIn], products: Iterable[Product]) -> list[OrderLine]:
    """Lo que ya estaba pedido conserva su precio; lo que se agrega va al precio de hoy y debe estar disponible."""
    by_id = {p.id: p for p in products if p.available}
    wanted: dict[int, int] = {}
    for item in items:
        wanted[item.product_id] = wanted.get(item.product_id, 0) + item.quantity
    lines: list[OrderLine] = []
    missing: list[int] = []
    for pid, quantity in wanted.items():
        for line in (i for i in old if i.product_id == pid):
            if kept := min(quantity, line.quantity):
                lines.append(line.model_copy(update={"quantity": kept}))
                quantity -= kept
        if not quantity:
            continue
        if pid not in by_id:
            missing.append(pid)
            continue
        product = by_id[pid]
        same = next((i for i in lines if (i.product_id, i.price, i.name) == (pid, product.price, product.name)), None)
        if same:
            same.quantity += quantity
        else:
            lines.append(OrderLine(product_id=pid, name=product.name, price=product.price, quantity=quantity))
    if missing:
        raise ProductsUnavailable(missing)
    return lines


FINISHED = ("entregado", "cancelado")
NOT_SOLD = ("cancelado", "por_pagar")

# Igual a Order.customer_can_change
CAN_CHANGE = (
    "((status = 'nuevo' AND payment <> 'validado') OR (status = 'por_pagar' AND payment IN ('pendiente', 'rechazado')))"
)


def _status_allowed(order: Order, status: OrderStatus) -> bool:
    """Un pedido sin pagar solo se puede cancelar: para que entre hay que validar el pago."""
    return status == "cancelado" or (status == "por_pagar") == (order.payment in UNPAID)


def _search_terms(q: str) -> tuple[str, str, str]:
    """(texto, número de pedido, dígitos de teléfono) a partir de lo escrito en el buscador."""
    text = q.strip().lower()
    digits = re.sub(r"[\s()+.#-]", "", text)
    digits = digits if digits.isdecimal() else ""
    return text, digits, "" if text.startswith("#") else digits


def _image_url(product_id: int) -> str:
    # La versión cambia con cada foto para que el navegador no muestre la anterior
    return f"/api/products/{product_id}/image?v={uuid.uuid4().hex[:8]}"


def _page(items: list[Order], counts: Mapping[OrderStatus, int], filters: OrderFilter) -> OrderPage:
    total = sum(n for status, n in counts.items() if not filters.status or status in filters.status)
    return OrderPage(items=items, total=total, counts=dict(counts))


class PostgresShop:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool
        self.inventory = PostgresInventory(pool)
        self.payments = PostgresPayments(pool, self._order)

    @classmethod
    async def create(cls, pool: asyncpg.Pool) -> "PostgresShop":
        shop = cls(pool)
        async with pool.acquire() as conn, conn.transaction():
            is_new = await conn.fetchval("SELECT to_regclass('products') IS NULL")
            await conn.execute(SCHEMA)
            if is_new:
                for product in DEMO_PRODUCTS:
                    await shop._insert(conn, product)
            await shop.inventory.create_tables(conn)
            await conn.execute(PAYMENTS_SCHEMA)
        return shop

    async def bot_settings(self) -> BotSettings:
        data = await self.pool.fetchval("SELECT data FROM shop_settings WHERE key = 'bot'")
        return BotSettings.model_validate_json(data) if data else BotSettings()

    async def save_bot_settings(self, settings: BotSettings) -> None:
        await self.pool.execute(
            "INSERT INTO shop_settings (key, data) VALUES ('bot', $1::jsonb) "
            "ON CONFLICT (key) DO UPDATE SET data = excluded.data",
            settings.model_dump_json(),
        )

    async def _insert(self, conn: Any, data: ProductIn) -> Product:
        row = await conn.fetchrow(
            f"INSERT INTO products ({', '.join(PRODUCT_COLUMNS)}) VALUES ($1, $2, $3, $4, $5, $6) RETURNING *",
            *(getattr(data, c) for c in PRODUCT_COLUMNS),
        )
        return Product(**row)

    async def products(self, only_available: bool = False) -> list[Product]:
        rows = await self.pool.fetch("SELECT * FROM products WHERE available OR NOT $1 ORDER BY id", only_available)
        return [Product(**r) for r in rows]

    async def add_product(self, data: ProductIn) -> Product:
        return await self._insert(self.pool, data)

    async def update_product(self, product_id: int, changes: dict[str, Any]) -> Product | None:
        columns = [c for c in PRODUCT_COLUMNS if c in changes]
        assignments = ", ".join(f"{c} = ${i}" for i, c in enumerate(columns, start=2)) or "id = id"
        row = await self.pool.fetchrow(
            f"UPDATE products SET {assignments} WHERE id = $1 RETURNING *",
            product_id, *(changes[c] for c in columns),
        )
        return Product(**row) if row else None

    async def delete_product(self, product_id: int) -> bool:
        return await self.pool.fetchval("DELETE FROM products WHERE id = $1 RETURNING id", product_id) is not None

    async def set_image(self, product_id: int, mime: str, data: bytes) -> Product | None:
        async with self.pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                "UPDATE products SET image_url = $2 WHERE id = $1 RETURNING *", product_id, _image_url(product_id)
            )
            if row is None:
                return None
            await conn.execute(
                "INSERT INTO product_images (product_id, mime, data) VALUES ($1, $2, $3) "
                "ON CONFLICT (product_id) DO UPDATE SET mime = excluded.mime, data = excluded.data",
                product_id, mime, data,
            )
        return Product(**row)

    async def image(self, product_id: int) -> tuple[str, bytes] | None:
        row = await self.pool.fetchrow("SELECT mime, data FROM product_images WHERE product_id = $1", product_id)
        return (row["mime"], row["data"]) if row else None

    async def create_order(self, data: OrderIn, chat: Chat | None = None) -> Order:
        rows = await self.pool.fetch(
            "SELECT * FROM products WHERE id = ANY($1::bigint[])", [i.product_id for i in data.items]
        )
        lines, total = _priced(data, [Product(**r) for r in rows])
        status, payment = _start(total, await self.payments.settings())
        instance, chat_id = chat or (None, None)
        async with self.pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                "INSERT INTO orders (id, customer_name, phone, delivery, address, notes, items, total, status, payment, "
                "chat_instance, chat_id) VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8, $9, $10, $11, $12) RETURNING *",
                uuid.uuid4().hex, data.customer_name, data.phone, data.delivery, data.address, data.notes,
                json.dumps([line.model_dump() for line in lines]), total, status, payment, instance, chat_id,
            )
            # La web no comprueba de quién es el teléfono: solo completa lo que falte, nunca reemplaza
            await conn.execute(
                "INSERT INTO customers AS c (phone, name, address) VALUES ($1, $2, $3) ON CONFLICT (phone) DO UPDATE SET "
                "name = coalesce(nullif(c.name, ''), excluded.name), "
                "address = coalesce(nullif(c.address, ''), excluded.address)",
                data.phone, data.customer_name, data.address,
            )
        return self._order(row)

    @staticmethod
    def _order(row: Any) -> Order:
        return Order(**{**row, "items": json.loads(row["items"])})

    async def orders(self, filters: OrderFilter) -> OrderPage:
        text, number, phone = _search_terms(filters.q)
        where = (
            "($1::timestamptz IS NULL OR created_at >= $1) AND ($2 = '' OR strpos(lower(customer_name), $2) > 0 "
            "OR strpos(lower(address), $2) > 0 OR number::text = $3 OR ($4 <> '' AND strpos(phone, $4) > 0)) "
            "AND ($5 = '' OR phone = $5)"
        )
        args = (filters.since, text, number, phone, filters.phone)
        counts = await self.pool.fetch(f"SELECT status, count(*) AS n FROM orders WHERE {where} GROUP BY status", *args)
        rows = await self.pool.fetch(
            f"SELECT * FROM orders WHERE {where} AND (cardinality($6::text[]) = 0 OR status = ANY($6)) "
            "ORDER BY number DESC LIMIT $7 OFFSET $8",
            *args, filters.status, filters.limit, filters.offset,
        )
        return _page([self._order(r) for r in rows], {r["status"]: r["n"] for r in counts}, filters)

    async def summary(self, since: datetime) -> Summary:
        row = await self.pool.fetchrow(
            "SELECT count(*) FILTER (WHERE status <> ALL($2::text[])) AS active, "
            "count(*) FILTER (WHERE created_at >= $1 AND status <> ALL($3::text[])) AS orders, "
            "coalesce(sum(total) FILTER (WHERE created_at >= $1 AND status <> ALL($3::text[])), 0)::bigint AS sales, "
            "count(*) FILTER (WHERE status = 'por_pagar' AND payment = 'en_revision') AS payments FROM orders",
            since, [*FINISHED, "por_pagar"], list(NOT_SOLD),
        )
        return Summary(**row, low_stock=await self.inventory.low_count())

    async def order(self, order_id: str) -> Order | None:
        row = await self.pool.fetchrow("SELECT * FROM orders WHERE id = $1", order_id)
        return self._order(row) if row else None

    async def set_status(
        self, order_id: str, status: OrderStatus, by_customer: bool = False
    ) -> Order | None:
        async with self.pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                f"UPDATE orders SET status = $2 WHERE id = $1 AND (NOT $3 OR {CAN_CHANGE}) "
                "AND ($2 = 'cancelado' OR ($2 = 'por_pagar') = (payment = ANY($4::text[]))) RETURNING *",
                order_id, status, by_customer, list(UNPAID),
            )
            if row is None:
                return None
            order = self._order(row)
            await self.inventory.order_changed(conn, order, row["stock_used"])
        return order

    async def edit_order(self, order_id: str, items: list[OrderLineIn]) -> Order | None:
        """None si el cliente ya no puede cambiarlo. Bloquea la fila: la cocina no puede empezarlo a mitad del cambio."""
        async with self.pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(f"SELECT * FROM orders WHERE id = $1 AND {CAN_CHANGE} FOR UPDATE", order_id)
            if row is None:
                return None
            products = await conn.fetch(
                "SELECT * FROM products WHERE id = ANY($1::bigint[])", [i.product_id for i in items]
            )
            lines = _edited(self._order(row).items, items, [Product(**p) for p in products])
            row = await conn.fetchrow(
                "UPDATE orders SET items = $2::jsonb, total = $3, payment_note = '', "
                "payment = CASE WHEN status = 'por_pagar' THEN 'pendiente' ELSE payment END WHERE id = $1 RETURNING *", order_id,
                json.dumps([line.model_dump() for line in lines]), order_total(lines),
            )
        return self._order(row)

    async def customer_wrote(self, phone: str, whatsapp_name: str, data: CustomerData) -> None:
        await self.pool.execute(
            "INSERT INTO customers AS c (phone, whatsapp_name, name, address, last_message_at) "
            "VALUES ($1, $2, $3, $4, now()) ON CONFLICT (phone) DO UPDATE SET "
            "whatsapp_name = coalesce(nullif(excluded.whatsapp_name, ''), c.whatsapp_name), "
            "name = coalesce(nullif(excluded.name, ''), c.name), "
            "address = coalesce(nullif(excluded.address, ''), c.address), last_message_at = now()",
            phone, whatsapp_name, data.name, data.address,
        )

    async def update_customer(self, phone: str, changes: dict[str, str]) -> Customer | None:
        columns = [c for c in CUSTOMER_COLUMNS if c in changes]
        if columns:
            assignments = ", ".join(f"{c} = ${i}" for i, c in enumerate(columns, start=2))
            await self.pool.execute(
                f"UPDATE customers SET {assignments} WHERE phone = $1", phone, *(changes[c] for c in columns)
            )
        return await self.customer(phone)

    async def customer(self, phone: str) -> Customer | None:
        row = await self.pool.fetchrow(f"{CUSTOMERS} WHERE c.phone = $1 GROUP BY c.phone", phone)
        return Customer(**row) if row else None

    async def customers(self, filters: CustomerFilter) -> CustomerPage:
        text, _, phone = _search_terms(filters.q)
        where = (
            "WHERE $1 = '' OR strpos(lower(c.name), $1) > 0 OR strpos(lower(c.whatsapp_name), $1) > 0 "
            "OR strpos(lower(c.address), $1) > 0 OR ($2 <> '' AND strpos(c.phone, $2) > 0)"
        )
        total = await self.pool.fetchval(f"SELECT count(*) FROM customers c {where}", text, phone)
        rows = await self.pool.fetch(
            f"{CUSTOMERS} {where} GROUP BY c.phone "
            "ORDER BY greatest(c.last_message_at, max(o.created_at)) DESC NULLS LAST, c.phone LIMIT $3 OFFSET $4",
            text, phone, filters.limit, filters.offset,
        )
        return CustomerPage(items=[Customer(**r) for r in rows], total=total)

    async def chat_state(self, key: str) -> dict[str, Any] | None:
        data = await self.pool.fetchval("SELECT data FROM chat_state WHERE key = $1", key)
        return json.loads(data) if data else None

    async def save_chat_state(self, key: str, data: dict[str, Any]) -> None:
        await self.pool.execute(
            "INSERT INTO chat_state (key, data) VALUES ($1, $2::jsonb) "
            "ON CONFLICT (key) DO UPDATE SET data = excluded.data, updated_at = now()",
            key, json.dumps(data),
        )

    async def delete_chat_state(self, key: str) -> None:
        await self.pool.execute("DELETE FROM chat_state WHERE key = $1", key)


class MemoryShop:
    """Para pruebas, para evaluar al bot o si no hay DATABASE_URL (se pierde al reiniciar)."""

    def __init__(self, products: Iterable[Product] | None = None) -> None:
        if products is None:
            products = [Product(id=i, **p.model_dump()) for i, p in enumerate(DEMO_PRODUCTS, start=1)]
        self._products = {p.id: p for p in products}
        self._bot = BotSettings()
        self.inventory = MemoryInventory(self._products)
        self._next_id = max(self._products, default=0) + 1
        self._images: dict[int, tuple[str, bytes]] = {}
        self._orders: dict[str, Order] = {}
        self.payments = MemoryPayments(self._orders)
        self._customers: dict[str, dict[str, Any]] = {}
        self._chats: dict[str, dict[str, Any]] = {}

    async def bot_settings(self) -> BotSettings:
        return self._bot

    async def save_bot_settings(self, settings: BotSettings) -> None:
        self._bot = settings

    async def products(self, only_available: bool = False) -> list[Product]:
        return [p for p in self._products.values() if p.available or not only_available]

    async def add_product(self, data: ProductIn) -> Product:
        product = Product(id=self._next_id, **data.model_dump())
        self._products[product.id] = product
        self._next_id += 1
        return product

    async def update_product(self, product_id: int, changes: dict[str, Any]) -> Product | None:
        if product_id not in self._products:
            return None
        self._products[product_id] = self._products[product_id].model_copy(update=changes)
        return self._products[product_id]

    async def delete_product(self, product_id: int) -> bool:
        self._images.pop(product_id, None)
        return self._products.pop(product_id, None) is not None

    async def set_image(self, product_id: int, mime: str, data: bytes) -> Product | None:
        product = await self.update_product(product_id, {"image_url": _image_url(product_id)})
        if product:
            self._images[product_id] = (mime, data)
        return product

    async def image(self, product_id: int) -> tuple[str, bytes] | None:
        return self._images.get(product_id)

    async def create_order(self, data: OrderIn, chat: Chat | None = None) -> Order:
        lines, total = _priced(data, self._products.values())
        status, payment = _start(total, await self.payments.settings())
        order = Order(
            **data.model_dump(exclude={"items", "expected_total"}),
            id=uuid.uuid4().hex,
            number=len(self._orders) + 1,
            status=status,
            payment=payment,
            items=lines,
            total=total,
            created_at=datetime.now(UTC),
        )
        self._orders[order.id] = order
        if chat:
            self.payments.chats[order.id] = chat
        saved = self._customer_row(data.phone)
        saved["name"] = saved["name"] or data.customer_name
        saved["address"] = saved["address"] or data.address
        return order

    async def orders(self, filters: OrderFilter) -> OrderPage:
        text, number, phone = _search_terms(filters.q)
        found = [
            o for o in reversed(self._orders.values())
            if (filters.since is None or o.created_at >= filters.since) and (not filters.phone or o.phone == filters.phone)
            and (
                not text or text in o.customer_name.lower() or text in o.address.lower()
                or str(o.number) == number or (phone and phone in o.phone)
            )
        ]
        items = [o for o in found if not filters.status or o.status in filters.status]
        page = items[filters.offset : filters.offset + filters.limit]
        return _page(page, Counter(o.status for o in found), filters)

    async def summary(self, since: datetime) -> Summary:
        orders = self._orders.values()
        valid = [o for o in orders if o.created_at >= since and o.status not in NOT_SOLD]
        return Summary(
            active=sum(o.status not in (*FINISHED, "por_pagar") for o in orders), orders=len(valid),
            sales=sum(o.total for o in valid), low_stock=await self.inventory.low_count(),
            payments=sum((o.status, o.payment) == ("por_pagar", "en_revision") for o in orders),
        )

    async def order(self, order_id: str) -> Order | None:
        return self._orders.get(order_id)

    async def set_status(
        self, order_id: str, status: OrderStatus, by_customer: bool = False
    ) -> Order | None:
        order = self._orders.get(order_id)
        if order is None or (by_customer and not order.customer_can_change) or not _status_allowed(order, status):
            return None
        self._orders[order_id] = self._orders[order_id].model_copy(update={"status": status})
        self.inventory.order_changed(self._orders[order_id])
        return self._orders[order_id]

    async def edit_order(self, order_id: str, items: list[OrderLineIn]) -> Order | None:
        order = self._orders.get(order_id)
        if order is None or not order.customer_can_change:
            return None
        lines = _edited(order.items, items, self._products.values())
        self._orders[order_id] = order.model_copy(
            update={
                "items": lines, "total": order_total(lines), "payment_note": "",
                "payment": "pendiente" if order.status == "por_pagar" else order.payment,
            }
        )
        return self._orders[order_id]

    def _customer_row(self, phone: str) -> dict[str, Any]:
        return self._customers.setdefault(phone, {
            "phone": phone, "name": "", "address": "", "whatsapp_name": "",
            "created_at": datetime.now(UTC), "last_message_at": None,
        })

    async def customer_wrote(self, phone: str, whatsapp_name: str, data: CustomerData) -> None:
        found = {"whatsapp_name": whatsapp_name, **data.model_dump()}
        self._customer_row(phone).update({k: v for k, v in found.items() if v}, last_message_at=datetime.now(UTC))

    async def update_customer(self, phone: str, changes: dict[str, str]) -> Customer | None:
        if phone in self._customers:
            self._customers[phone].update(changes)
        return await self.customer(phone)

    async def customer(self, phone: str) -> Customer | None:
        if phone not in self._customers:
            return None
        orders = [o for o in self._orders.values() if o.phone == phone]
        valid = [o for o in orders if o.status not in NOT_SOLD]
        return Customer(
            **self._customers[phone], orders=len(valid), spent=sum(o.total for o in valid),
            last_order_at=max((o.created_at for o in orders), default=None),
        )

    async def customers(self, filters: CustomerFilter) -> CustomerPage:
        text, _, digits = _search_terms(filters.q)
        found = [
            c for phone in self._customers if (c := await self.customer(phone))
            and (
                any(text in v.lower() for v in (c.name, c.whatsapp_name, c.address)) or (digits and digits in c.phone)
            )
        ]
        found.sort(key=lambda c: max(d for d in (c.last_message_at, c.last_order_at, c.created_at) if d), reverse=True)
        return CustomerPage(items=found[filters.offset : filters.offset + filters.limit], total=len(found))

    async def chat_state(self, key: str) -> dict[str, Any] | None:
        return self._chats.get(key)

    async def save_chat_state(self, key: str, data: dict[str, Any]) -> None:
        self._chats[key] = data

    async def delete_chat_state(self, key: str) -> None:
        self._chats.pop(key, None)
