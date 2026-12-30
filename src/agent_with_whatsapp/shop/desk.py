"""Mesa de pedidos: todo lo que un cliente puede hacer con su pedido mientras conversa.

La usan los agentes (Claude o guiado) y es igual en WhatsApp y en la web. Lo que cambia es la identidad:

- WhatsApp: el teléfono está verificado, así que se usan su ficha y todos sus pedidos.
- Web: cualquiera puede escribir un teléfono ajeno. Solo se recuerda lo que se dio en ese mismo navegador y nunca se
  muestra la ficha guardada de ese número.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from .models import Delivery, Order, OrderFilter, OrderIn, OrderLine, OrderLineIn, Phone, Product, order_total
from .payments import Chat, money, payment_text
from .store import ProductsUnavailable, ShopStore, TotalChanged

MAX_QUANTITY = 50
MAX_LINES = 50
_phone = TypeAdapter(Phone)


class DeskError(Exception):
    """No se pudo hacer; el mensaje sirve tanto para el agente como para el cliente."""


class InKitchen(DeskError):
    """La cocina ya lo empezó o hay un pago de por medio: ni el cliente ni el bot pueden tocarlo, lo revisa un encargado."""

    def __init__(self, order: Order, kind: Literal["cancelacion", "cambio"]) -> None:
        what = "cancelar" if kind == "cancelacion" else "cambiar"
        self.why = "ya tiene un pago" if order.status in ("por_pagar", "nuevo") else "ya entró a cocina"
        super().__init__(f"El pedido #{order.number} {self.why}: solo un encargado puede decidir si se puede {what}.")
        self.order = order
        self.kind = kind


class Memory(BaseModel):
    """Lo que se recuerda de una conversación entre mensaje y mensaje."""

    name: str = ""
    phone: str = ""
    address: str = ""
    cart: dict[int, int] = Field(default_factory=dict)  # producto -> cantidad
    order_ids: list[str] = Field(default_factory=list)  # pedidos hechos aquí, el más reciente primero
    quote: list[OrderLine] = Field(default_factory=list)  # productos y precios del último total que vio el cliente
    # Solo para el agente guiado: en qué parte del pedido va
    step: str = ""
    delivery: Delivery | Literal[""] = ""
    address_ok: bool = False


class Cart(BaseModel):
    lines: list[OrderLine]
    total: int
    removed: int = 0  # productos que se quitaron porque ya no están disponibles

    def text(self) -> str:
        """El desglose que lee el cliente. Lo escribe el código para que ningún agente altere las cifras."""
        if not self.lines:
            return "Tu pedido está vacío."
        lines = "\n".join(f"{i.quantity} × {i.name}: {money(i.price * i.quantity)}" for i in self.lines)
        note = "\nQuité lo que se acaba de agotar." if self.removed else ""
        return f"Tu pedido:\n{lines}\nTotal: {money(self.total)}{note}"


def _signature(lines: list[OrderLine]) -> dict[int, tuple[int, int]]:
    """Qué se cobra, sin importar el orden (Postgres no conserva el del carrito)."""
    return {i.product_id: (i.price, i.quantity) for i in lines}


class OrderDesk:
    def __init__(self, shop: ShopStore, key: str, memory: Memory, verified_phone: str | None) -> None:
        self.shop = shop
        self.key = key
        self.memory = memory
        self.verified = verified_phone is not None
        # Resultado del turno, para que cada canal lo muestre a su manera
        self.products: list[Product] = []
        self.options: list[str] = []
        self.placed: Order | None = None
        self.shown: Order | None = None  # pedido para enlazar en la web
        self.chat: Chat | None = None  # por dónde avisarle al cliente sobre su pedido
        self.unpaid: Order | None = None  # pedido cuyos datos de pago hay que mostrar (ver with_payment)
        self.send_menu = False  # el cliente quiere la carta: va en PDF
        self.off_topic = False  # el agente marcó el mensaje como ajeno al restaurante (ver conversation/spam.py)
        self.show_total = False  # el agente pidió mostrar el desglose: lo añade with_total

    @classmethod
    async def open(cls, shop: ShopStore, key: str, verified_phone: str | None = None) -> "OrderDesk":
        memory = Memory.model_validate(await shop.chat_state(key) or {})
        if verified_phone:
            memory.phone = verified_phone
            if customer := await shop.customer(verified_phone):
                memory.name = customer.name or memory.name
                memory.address = customer.address or memory.address
        return cls(shop, key, memory, verified_phone)

    async def commit(self) -> None:
        await self.shop.save_chat_state(self.key, self.memory.model_dump(mode="json"))

    # ---------------- Carta y carrito ----------------
    async def menu(self) -> list[Product]:
        return await self.shop.products(only_available=True)

    async def cart(self) -> Cart:
        products = {p.id: p for p in await self.menu()}
        kept = {pid: q for pid, q in self.memory.cart.items() if pid in products}
        removed = len(self.memory.cart) - len(kept)
        if removed:
            self.memory.cart = kept
            await self.commit()
        lines = [
            OrderLine(product_id=pid, name=products[pid].name, price=products[pid].price, quantity=q)
            for pid, q in kept.items()
        ]
        return Cart(lines=lines, total=order_total(lines), removed=removed)

    async def calculate(self, items: list[tuple[int, int]]) -> Cart:
        """Cuánto costarían esos productos, sin tocar el carrito."""
        products = {p.id: p for p in await self.menu()}
        quantities: dict[int, int] = {}
        for product_id, quantity in items:
            if product_id not in products:
                raise DeskError(f"El producto {product_id} no está disponible.")
            if quantity < 1:
                raise DeskError("La cantidad debe ser mayor que cero.")
            quantities[product_id] = quantities.get(product_id, 0) + quantity
            if quantities[product_id] > MAX_QUANTITY:
                raise DeskError(f"Máximo {MAX_QUANTITY} unidades de cada producto.")
        lines = [
            OrderLine(product_id=pid, name=products[pid].name, price=products[pid].price, quantity=q)
            for pid, q in quantities.items()
        ]
        return Cart(lines=lines, total=order_total(lines))

    async def quote(self) -> Cart:
        """El carrito que se le va a mostrar al cliente: `place` solo acepta exactamente eso."""
        cart = await self.cart()
        self.memory.quote = cart.lines
        await self.commit()
        return cart

    async def with_total(self, text: str) -> str:
        """Añade el desglose a la respuesta del agente si lo pidió. Se cotiza aquí, cuando de verdad se va a mostrar."""
        if not self.show_total or not self.memory.cart:
            return text
        return f"{text}\n\n{(await self.quote()).text()}"

    async def quote_is_current(self) -> bool:
        return _signature((await self.cart()).lines) == _signature(self.memory.quote)

    async def set_quantity(self, product_id: int, quantity: int) -> Cart:
        """Deja el producto en esa cantidad; 0 lo quita."""
        if quantity <= 0:
            self.memory.cart.pop(product_id, None)
        else:
            if quantity > MAX_QUANTITY:
                raise DeskError(f"Máximo {MAX_QUANTITY} unidades de cada producto.")
            if product_id not in {p.id for p in await self.menu()}:
                raise DeskError("Ese producto no está disponible.")
            if product_id not in self.memory.cart and len(self.memory.cart) >= MAX_LINES:
                raise DeskError("El pedido ya tiene demasiados productos distintos.")
            self.memory.cart[product_id] = quantity
        await self.commit()
        return await self.cart()

    # ---------------- Datos del cliente ----------------
    async def save_customer(self, name: str = "", address: str = "", phone: str = "") -> None:
        """Lo vacío no cambia."""
        name, address = " ".join(name.split())[:80], " ".join(address.split())[:200]
        if phone:
            try:
                phone = _phone.validate_python(phone)
            except ValidationError as exc:
                raise DeskError("El teléfono debe tener entre 7 y 15 dígitos.") from exc
            if self.verified and phone != self.memory.phone:
                raise DeskError("El pedido queda con el número de WhatsApp desde el que se escribe; no se puede cambiar.")
            self.memory.phone = phone
        self.memory.name = name or self.memory.name
        self.memory.address = address or self.memory.address
        if self.verified and (changes := {k: v for k, v in (("name", name), ("address", address)) if v}):
            await self.shop.update_customer(self.memory.phone, changes)
        await self.commit()

    # ---------------- Pedidos ----------------
    async def place(self, delivery: Delivery, *, address: str = "", notes: str = "") -> Order:
        """Crea el pedido solo si es igual a lo último que se le mostró al cliente (ver `quote`)."""
        cart = await self.cart()
        if not cart.lines:
            raise DeskError("El carrito está vacío.")
        missing = [label for label, value in (("nombre", self.memory.name), ("teléfono", self.memory.phone)) if not value]
        address = address.strip() or self.memory.address
        if delivery == "domicilio" and not address:
            missing.append("dirección")
        if missing:
            raise DeskError(f"Falta: {', '.join(missing)}.")
        if not self.memory.quote:
            raise DeskError("El cliente aún no ha visto el total. Muéstraselo y espera a que lo acepte.")
        if _signature(cart.lines) != _signature(self.memory.quote):
            raise DeskError("El pedido o sus precios cambiaron. Muestra el total de nuevo y espera a que lo acepte.")
        try:
            order = await self.shop.create_order(OrderIn(
                customer_name=self.memory.name, phone=self.memory.phone, delivery=delivery,
                address=address if delivery == "domicilio" else "", notes=notes,
                items=[{"product_id": i.product_id, "quantity": i.quantity} for i in cart.lines],  # type: ignore[list-item]
                expected_total=cart.total,
            ), self.chat)
        except ValidationError as exc:
            raise DeskError("Hay datos no válidos: revisa la dirección (máx. 200 letras) y la nota (máx. 300).") from exc
        except ProductsUnavailable as exc:
            raise DeskError("Un producto se acaba de agotar. Revisa el carrito.") from exc
        except TotalChanged as exc:
            raise DeskError("Un precio acaba de cambiar. Muestra el total de nuevo y espera a que lo acepte.") from exc
        self.placed, self.show_total = order, False
        self.unpaid = order if order.status == "por_pagar" else None
        await self.remember(order)
        return order

    async def ask_payment(self) -> Order | None:
        """Muestra los datos de pago del último pedido que lo espera, si hay."""
        self.unpaid = next((o for o in await self.orders(20) if o.status == "por_pagar"), None)
        self.shown = self.unpaid or self.shown
        return self.unpaid

    async def with_payment(self, text: str, web: bool) -> str:
        """Añade los datos de pago a la respuesta. Lo usan los canales, así salen aunque el agente falle."""
        if self.unpaid is None:
            return text
        return f"{text}\n\n{payment_text(self.unpaid, await self.shop.payments.settings(), web)}"

    async def remember(self, order: Order) -> None:
        """Deja listos los datos para el próximo pedido y empieza un carrito nuevo."""
        m = self.memory
        m.name, m.phone, m.address = order.customer_name, order.phone, m.address or order.address
        m.order_ids = [order.id, *m.order_ids][:20]
        m.cart, m.step, m.delivery, m.address_ok, m.quote = {}, "", "", False, []
        await self.commit()

    async def orders(self, limit: int = 5) -> list[Order]:
        if self.verified:
            return (await self.shop.orders(OrderFilter(phone=self.memory.phone, limit=limit))).items
        found = [await self.shop.order(order_id) for order_id in self.memory.order_ids[:limit]]
        return [o for o in found if o]

    async def cancel(self, number: int) -> Order:
        order = await self._mine(number)
        cancelled = await self.shop.set_status(order.id, "cancelado", by_customer=True)
        if cancelled is None:
            raise await self._too_late(order, "cancelacion")
        return cancelled

    async def edit(self, number: int, items: list[OrderLineIn]) -> Order:
        """Deja el pedido con esos productos. Solo mientras la cocina no lo empiece."""
        order = await self._mine(number)
        try:
            edited = await self.shop.edit_order(order.id, items)
        except ProductsUnavailable as exc:
            raise DeskError("Lo que quieres agregar ya no está disponible.") from exc
        if edited is None:
            raise await self._too_late(order, "cambio")
        return edited

    async def set_order_quantity(self, number: int, product_id: int, quantity: int) -> Order:
        """Cambia un solo producto de un pedido hecho; 0 lo quita."""
        wanted: dict[int, int] = {}
        for line in (await self._mine(number)).items:
            wanted[line.product_id] = wanted.get(line.product_id, 0) + line.quantity
        wanted[product_id] = max(0, quantity)
        items = {pid: q for pid, q in wanted.items() if q}
        if not items:
            raise DeskError("El pedido quedaría vacío. Si ya no lo quiere, hay que cancelarlo.")
        if max(items.values()) > MAX_QUANTITY or len(items) > MAX_LINES:
            raise DeskError(f"Máximo {MAX_QUANTITY} unidades de cada producto.")
        return await self.edit(number, [OrderLineIn(product_id=pid, quantity=q) for pid, q in items.items()])

    async def _mine(self, number: int) -> Order:
        order = next((o for o in await self.orders(20) if o.number == number), None)
        if order is None:
            raise DeskError(f"No encuentro el pedido #{number} entre los tuyos.")
        return order

    async def _too_late(self, order: Order, kind: Literal["cancelacion", "cambio"]) -> DeskError:
        now = await self.shop.order(order.id) or order  # pudo cambiar mientras tanto
        if now.status in ("entregado", "cancelado"):
            what = "cancelar" if kind == "cancelacion" else "cambiar"
            return DeskError(f"El pedido #{now.number} ya no se puede {what}: está {now.status}.")
        return InKitchen(now, kind)

    def profile(self) -> dict[str, Any]:
        return self.memory.model_dump(include={"name", "phone", "address"})
