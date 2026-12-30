"""Agente guiado: toma pedidos con preguntas y botones, sin IA ni costo.

Entiende frases sencillas ("2 hamburguesas y una limonada"). Es el del chat web cuando no hay ANTHROPIC_API_KEY y su
respaldo cuando Claude falla o se llega al límite diario.
"""

import re
import unicodedata

from ..config import Settings
from ..shop import DeskError, Order, OrderDesk, Product, extract_customer
from .base import WEB, Reply, Turn

_NUMBERS = {w: n for n, w in enumerate("cero un dos tres cuatro cinco seis siete ocho nueve diez".split())} | {"una": 1, "uno": 1}
_YES = {"si", "sip", "dale", "ok", "okay", "claro", "listo", "correcto", "confirmo", "confirmar", "vale", "bueno", "perfecto"}
_NO = {"no", "otra", "otro", "cambiar", "diferente", "nueva"}
_CHECKOUT = {"finalizar", "confirmar", "terminar", "pagar"}
_MENU = {"menu", "carta", "productos", "precios", "venden", "ofrecen"}
_REMOVE = {"quita", "quitar", "quitame", "elimina", "eliminar", "borra", "borrar"}
_FILLER = {"de", "del", "la", "el", "los", "las", "con", "y", "en", "a", "porcion"}
STATUS = {
    "nuevo": "recibido", "preparando": "en preparación", "listo": "listo", "en_camino": "en camino",
    "entregado": "entregado", "cancelado": "cancelado",
}


def money(value: int) -> str:
    return "$" + f"{value:,}".replace(",", ".")


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFD", text.lower())
    return re.findall(r"[a-z0-9]+", "".join(c for c in plain if not unicodedata.combining(c)))


def wants_menu(text: str) -> bool:
    return bool(_MENU & set(_words(text)))


def _same(a: str, b: str) -> bool:
    return a == b or any(x + end == y for x, y in ((a, b), (b, a)) for end in ("s", "es"))


def find_products(text: str, menu: list[Product]) -> tuple[list[tuple[Product, int]], list[Product]]:
    """(productos con cantidad, productos entre los que hay duda)"""
    words = _words(text)
    names = {p.id: [w for w in _words(p.name) if w not in _FILLER] for p in menu}
    found: list[tuple[Product, int]] = []
    unsure: list[Product] = []
    used: set[int] = set()  # palabras que ya son parte de un producto: el "pollo" de "arroz con pollo" no es otro
    for i, word in enumerate(words):
        candidates = [p for p in menu if names[p.id] and _same(names[p.id][0], word)]
        if i in used or not candidates:
            continue
        after: dict[int, str] = {}
        for j, w in enumerate(words[i + 1 : i + 6], start=i + 1):
            if w.isdecimal() or w in _NUMBERS or _same(w, word):
                break  # empieza otro producto
            after[j] = w
        match = {p.id: {j for j, w in after.items() if any(_same(n, w) for n in names[p.id][1:])} for p in candidates}
        if len(word) <= 2:  # "te pido…" no es "té frío"
            candidates = [p for p in candidates if match[p.id]]
            if not candidates:
                continue
        top = max(len(match[p.id]) for p in candidates)
        best = [p for p in candidates if len(match[p.id]) == top]
        # "un croissant" es el sencillo, aunque también haya de chocolate
        exact = [p for p in best if len(names[p.id]) == 1 + top]
        best = exact if len(exact) == 1 else best
        used |= match[best[0].id]
        if len(best) > 1:
            unsure += best
            continue
        before = [w for w in words[max(0, i - 3) : i] if w not in _FILLER][-1:]
        number = before[0] if before else ""
        found.append((best[0], int(number) if number.isdecimal() and len(number) < 4 else _NUMBERS.get(number, 1)))
    return found, unsure


class GuidedAgent:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def reply(self, turn: Turn) -> Reply:
        desk = turn.desk
        if desk is None:
            return Reply(text=self.settings.agent_generic_message)
        if turn.instance != WEB and {"humano", "asesor", "persona"} & set(_words(turn.text)):
            return Reply(handoff=True, handoff_reason="El cliente pidió un humano")
        step, desk.memory.step = desk.memory.step, ""
        try:
            text = await self._answer(desk, turn.text.strip(), step)
        except DeskError as exc:
            desk.memory.step = step
            text = str(exc)
        await desk.commit()
        return Reply(text=text)

    async def _answer(self, desk: OrderDesk, text: str, step: str) -> str:
        words = set(_words(text))
        first = next(iter(_words(text)), "")
        m = desk.memory

        # ---------------- Órdenes que valen en cualquier momento ----------------
        if words & {"cancelar", "cancela", "cancelen"}:
            return await self._cancel(desk, text)
        if "vaciar" in words:
            m.cart = {}
            return await self._show_menu(desk, "Listo, tu pedido quedó vacío. ¿Qué quieres pedir?")
        if re.search(r"\bmis pedidos\b|\bmi pedido\b|\bestado\b", text.lower()) and not words & _CHECKOUT:
            return await self._orders(desk)
        if words & _MENU:
            desk.send_menu = True
            return await self._show_menu(desk, "Esta es nuestra carta. ¿Qué te provoca?")
        if words & {"repetir", "siempre", "mismo"} and (orders := await desk.orders(1)):
            return await self._repeat(desk, orders[0])

        # ---------------- Respuesta a lo que se acaba de preguntar ----------------
        found = extract_customer(text)
        if step in ("address", "name", "phone") and words & _CHECKOUT and len(words) <= 3:
            return await self._next(desk)  # el botón "Finalizar pedido" no es una dirección ni un nombre
        if step == "delivery" and words & {"domicilio", "recoger", "recojo"}:
            m.delivery = "domicilio" if "domicilio" in words else "recoger"
            return await self._next(desk)
        if step == "address_ok":
            if found.address:
                return await self._address(desk, found.address)
            if first in _NO or "otra" in words:
                m.step = "address"
                return "¿A qué dirección te lo enviamos? Incluye apartamento, barrio o alguna referencia."
            if first in _YES:
                m.address_ok = True
                return await self._next(desk)
        if step == "address" and len(text) >= 5:
            return await self._address(desk, found.address or text)
        if step == "name" and not re.search(r"\d", text) and 1 <= len(text.split()) <= 6:
            await desk.save_customer(name=found.name or text)
            return await self._next(desk)
        if step == "phone":
            await desk.save_customer(phone=text)
            return await self._next(desk)
        if step == "confirm":
            if first in _YES:
                return await self._place(desk)
            if first in _NO:
                m.delivery, m.address_ok = "", False
                desk.options = ["Ver carta", "Vaciar", "Finalizar pedido"]
                return "¿Qué quieres cambiar? Puedes agregar productos, decir “quitar limonada” o finalizar para corregir la entrega."

        # ---------------- Productos ----------------
        products, unsure = find_products(text, await desk.menu())
        if products or unsure:
            return await self._change_cart(desk, products, unsure, remove=bool(words & _REMOVE))
        if found.name or found.address:
            await desk.save_customer(found.name, found.address)
        if words & _CHECKOUT or step or (m.cart and (found.name or found.address)):
            return await self._next(desk)
        return await self._welcome(desk)

    async def _welcome(self, desk: OrderDesk) -> str:
        orders, cart = await desk.orders(1), await desk.cart()
        desk.options = [
            *(["Finalizar pedido"] if cart.lines else []), "Ver carta", *(["Repetir último pedido", "Mis pedidos"] if orders else []),
        ]
        hello = f"Hola, {desk.memory.name.split()[0]} 👋" if desk.memory.name else "Hola 👋"
        return f"{hello} Puedo tomar tu pedido. Escribe lo que quieres, por ejemplo “2 hamburguesas y una limonada”."

    async def _show_menu(self, desk: OrderDesk, text: str) -> str:
        desk.products = await desk.menu()
        return text if desk.products else "Ahora mismo no hay productos disponibles."

    async def _change_cart(
        self, desk: OrderDesk, products: list[tuple[Product, int]], unsure: list[Product], *, remove: bool
    ) -> str:
        for product, quantity in products:
            current = desk.memory.cart.get(product.id, 0)
            await desk.set_quantity(product.id, 0 if remove else current + quantity)
        desk.memory.step = ""
        if unsure:
            desk.products = unsure
        summary = await self._cart_text(desk)
        if desk.memory.cart:
            desk.options = ["Finalizar pedido", "Ver carta"]
        return f"{summary}\n\n¿Cuál de estos quieres?" if unsure else summary

    async def _cart_text(self, desk: OrderDesk) -> str:
        cart = await desk.cart()
        if not cart.lines:
            return "Tu pedido está vacío."
        lines = "\n".join(f"{i.quantity} × {i.name}: {money(i.price * i.quantity)}" for i in cart.lines)
        note = "\nQuité lo que se acaba de agotar." if cart.removed else ""
        return f"Tu pedido:\n{lines}\nTotal: {money(cart.total)}{note}"

    async def _repeat(self, desk: OrderDesk, last: Order) -> str:
        available = {p.id for p in await desk.menu()}
        desk.memory.cart = {i.product_id: i.quantity for i in last.items if i.product_id in available}
        if len(desk.memory.cart) < len(last.items):
            desk.options = ["Finalizar pedido", "Ver carta"] if desk.memory.cart else ["Ver carta"]
            return f"Algo de tu último pedido ya no está disponible.\n\n{await self._cart_text(desk)}"
        return await self._next(desk)

    async def _address(self, desk: OrderDesk, address: str) -> str:
        await desk.save_customer(address=address)
        desk.memory.address_ok = True
        return await self._next(desk)

    async def _next(self, desk: OrderDesk) -> str:
        """Pregunta lo primero que falte para poder hacer el pedido."""
        m = desk.memory
        cart = await desk.cart()
        if not cart.lines:
            return await self._show_menu(desk, "Todavía no has elegido nada. ¿Qué te provoca?")
        if not m.delivery:
            m.step, desk.options = "delivery", ["Domicilio", "Recoger en el local"]
            return "¿Te lo enviamos a domicilio o lo recoges?"
        if m.delivery == "domicilio" and not m.address_ok:
            if m.address:
                m.step, desk.options = "address_ok", ["Sí, a esa dirección", "Usar otra dirección"]
                return f"Ya tengo registrada esta dirección:\n{m.address}\n\n¿Te lo envío ahí?"
            m.step = "address"
            return "¿A qué dirección te lo enviamos? Incluye apartamento, barrio o alguna referencia."
        if not m.name:
            m.step = "name"
            return "¿A nombre de quién va el pedido?"
        if not m.phone:
            m.step = "phone"
            return "¿A qué número de WhatsApp te podemos escribir?"
        m.step, m.quoted = "confirm", cart.total
        desk.options = ["Confirmar pedido", "Cambiar algo"]
        where = f"Domicilio: {m.address}" if m.delivery == "domicilio" else "Recoges en el local"
        return f"{await self._cart_text(desk)}\n{where}\nA nombre de {m.name}, {m.phone}\n\n¿Lo confirmo?"

    async def _place(self, desk: OrderDesk) -> str:
        m = desk.memory
        if (await desk.cart()).total != m.quoted:
            return f"Tu pedido cambió, revísalo de nuevo.\n\n{await self._next(desk)}"
        order = await desk.place(m.delivery or "recoger", expected_total=m.quoted)
        desk.options = ["Mis pedidos"]
        return f"¡Listo! Recibimos tu pedido #{order.number} por {money(order.total)}. Puedes preguntarme por él cuando quieras."

    async def _orders(self, desk: OrderDesk) -> str:
        orders = await desk.orders()
        if not orders:
            return await self._show_menu(desk, "Todavía no tienes pedidos aquí. ¿Qué te provoca?")
        desk.options = ["Repetir último pedido", *(f"Cancelar pedido #{o.number}" for o in orders if o.status == "nuevo")][:4]
        return "Tus pedidos:\n" + "\n".join(f"#{o.number}: {STATUS[o.status]}, {money(o.total)}" for o in orders)

    async def _cancel(self, desk: OrderDesk, text: str) -> str:
        if number := re.search(r"\d{1,15}", text):
            order = await desk.cancel(int(number[0]))
            desk.options = ["Ver carta"]
            return f"Cancelé tu pedido #{order.number}."
        open_orders = [o for o in await desk.orders() if o.status == "nuevo"]
        if open_orders:
            desk.options = [f"Cancelar pedido #{o.number}" for o in open_orders][:4]
            return "¿Cuál quieres cancelar?"
        if desk.memory.cart:
            desk.options = ["Vaciar", "Finalizar pedido"]
            return "Aún no has confirmado este pedido. ¿Lo vacío?"
        return "No tienes pedidos que se puedan cancelar. Si ya está en preparación, comunícate con el restaurante."
