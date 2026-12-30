"""Mesa de pedidos: todo lo que un cliente puede hacer con su pedido mientras conversa.

La usan los agentes (Claude o guiado) y es igual en WhatsApp y en la web. Lo que cambia es la identidad:

- WhatsApp: el teléfono está verificado, así que se usan su ficha y todos sus pedidos.
- Web: cualquiera puede escribir un teléfono ajeno. Solo se recuerda lo que se dio en ese mismo navegador y nunca se
  muestra la ficha guardada de ese número.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from .models import Delivery, Order, OrderFilter, OrderIn, OrderLine, Phone, Product
from .store import ProductsUnavailable, ShopStore

MAX_QUANTITY = 50
MAX_LINES = 50
_phone = TypeAdapter(Phone)


class DeskError(Exception):
    """No se pudo hacer; el mensaje sirve tanto para el agente como para el cliente."""


class Memory(BaseModel):
    """Lo que se recuerda de una conversación entre mensaje y mensaje."""

    name: str = ""
    phone: str = ""
    address: str = ""
    cart: dict[int, int] = Field(default_factory=dict)  # producto -> cantidad
    order_ids: list[str] = Field(default_factory=list)  # pedidos hechos aquí, el más reciente primero
    # Solo para el agente guiado: en qué parte del pedido va
    step: str = ""
    delivery: Delivery | Literal[""] = ""
    address_ok: bool = False
    quoted: int = 0  # total que el cliente vio antes de confirmar


class Cart(BaseModel):
    lines: list[OrderLine]
    total: int
    removed: int = 0  # productos que se quitaron porque ya no están disponibles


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
        self.send_menu = False  # el cliente quiere la carta: va en PDF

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
        return Cart(lines=lines, total=sum(i.price * i.quantity for i in lines), removed=removed)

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
    async def place(self, delivery: Delivery, *, address: str = "", notes: str = "", expected_total: int) -> Order:
        """Crea el pedido. `expected_total` es lo que aceptó el cliente: si algo cambió, hay que volver a confirmar."""
        cart = await self.cart()
        if not cart.lines:
            raise DeskError("El carrito está vacío.")
        if cart.total != expected_total:
            raise DeskError(f"El total cambió: ahora es {cart.total}. Confírmalo de nuevo con el cliente.")
        missing = [label for label, value in (("nombre", self.memory.name), ("teléfono", self.memory.phone)) if not value]
        address = address.strip() or self.memory.address
        if delivery == "domicilio" and not address:
            missing.append("dirección")
        if missing:
            raise DeskError(f"Falta: {', '.join(missing)}.")
        try:
            order = await self.shop.create_order(OrderIn(
                customer_name=self.memory.name, phone=self.memory.phone, delivery=delivery,
                address=address if delivery == "domicilio" else "", notes=notes,
                items=[{"product_id": i.product_id, "quantity": i.quantity} for i in cart.lines],  # type: ignore[list-item]
            ))
        except ValidationError as exc:
            raise DeskError("Hay datos no válidos: revisa la dirección (máx. 200 letras) y la nota (máx. 300).") from exc
        except ProductsUnavailable as exc:
            raise DeskError("Un producto se acaba de agotar. Revisa el carrito.") from exc
        self.placed = order
        await self.remember(order)
        return order

    async def remember(self, order: Order) -> None:
        """Deja listos los datos para el próximo pedido y empieza un carrito nuevo."""
        m = self.memory
        m.name, m.phone, m.address = order.customer_name, order.phone, m.address or order.address
        m.order_ids = [order.id, *m.order_ids][:20]
        m.cart, m.step, m.delivery, m.address_ok, m.quoted = {}, "", "", False, 0
        await self.commit()

    async def orders(self, limit: int = 5) -> list[Order]:
        if self.verified:
            return (await self.shop.orders(OrderFilter(phone=self.memory.phone, limit=limit))).items
        found = [await self.shop.order(order_id) for order_id in self.memory.order_ids[:limit]]
        return [o for o in found if o]

    async def cancel(self, number: int) -> Order:
        order = next((o for o in await self.orders(20) if o.number == number), None)
        if order is None:
            raise DeskError(f"No encuentro el pedido #{number} entre los tuyos.")
        cancelled = await self.shop.set_status(order.id, "cancelado", only_from="nuevo")
        if cancelled is None:
            raise DeskError(f"El pedido #{number} ya no se puede cancelar por aquí: está {order.status.replace('_', ' ')}.")
        return cancelled

    def profile(self) -> dict[str, Any]:
        return self.memory.model_dump(include={"name", "phone", "address"})
