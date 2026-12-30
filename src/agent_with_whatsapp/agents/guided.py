"""Agente guiado: toma pedidos con preguntas y botones, sin IA ni costo.

Entiende frases sencillas ("2 hamburguesas y una limonada"). Es el del chat web cuando no hay ANTHROPIC_API_KEY y su
respaldo cuando Claude falla o se llega al límite diario.
"""

import re
import unicodedata

from ..config import Settings
from ..shop import DeskError, InKitchen, Order, OrderDesk, Product, extract_customer
from ..shop.desk import money
from .base import WEB, Reply, Turn

_NUMBERS = {w: n for n, w in enumerate("cero un dos tres cuatro cinco seis siete ocho nueve diez".split())} | {"una": 1, "uno": 1}
_YES = {"si", "sip", "dale", "ok", "okay", "claro", "listo", "correcto", "confirmo", "confirmar", "vale", "bueno", "perfecto"}
_NO = {"no", "otra", "otro", "cambiar", "diferente", "nueva"}
_CHECKOUT = {"finalizar", "confirmar", "terminar", "pagar"}
_MENU = {"menu", "carta", "productos", "precios", "venden", "ofrecen"}
_PAYMENT = {"pago", "pagos", "pagar", "cuenta", "cuentas", "nequi", "daviplata", "bancolombia", "transferir", "transferencia", "comprobante"}
_REMOVE = {"quita", "quitar", "quitame", "elimina", "eliminar", "borra", "borrar"}
_GREETING = {"hola", "holi", "holis", "buenas", "buenos", "buen", "quiubo", "hello", "hi", "hey"}
_THANKS = {"gracias", "chao", "adios"}
_FILLER = {"de", "del", "la", "el", "los", "las", "con", "y", "en", "a", "porcion"}
STATUS = {
    "por_pagar": "esperando el pago", "nuevo": "recibido", "preparando": "en preparación", "listo": "listo", "en_camino": "en camino",
    "entregado": "entregado", "cancelado": "cancelado",
}


PAYMENT_ANSWER = {
    "pendiente": "Claro, aquí tienes los datos.",
    "en_revision": "Ya tenemos tu comprobante y lo estamos revisando. Por si necesitas los datos otra vez:",
    "rechazado": "Todavía no pudimos confirmar tu pago. Estos son los datos correctos:",
}


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFD", text.lower())
    return re.findall(r"[a-z0-9]+", "".join(c for c in plain if not unicodedata.combining(c)))


def wants_menu(text: str) -> bool:
    return bool(_MENU & set(_words(text)))


_CLAIM = {"reclamo", "reclamos", "reclamar", "queja", "quejas", "quejarme", "reembolso", "devolucion", "pesimo", "pesima"}
_CLAIM_TEXT = re.compile(
    r"\b(mal estado|(llego|vino|esta|estaba) (muy |todo |toda )?(frio|fria|danad[oa]|crud[oa]|quemad[oa]|incomplet[oa])"
    r"|(llego|vino) mal|pedido (equivocado|incompleto)|no (me )?(ha |a )?(llego|llegado)|nunca llego"
    r"|(falto|faltaron) (un|una|el|la|los|las|\d+))\b"
)
_PERSON = {"humano", "asesor", "asesora", "encargado", "encargada", "administrador", "administradora"}
_TALK = {"hablar", "comunicarme", "comunicame", "comunicar", "contactar", "atienda", "pasame"}
_CANCEL = {"cancelar", "cancela", "cancelen", "cancelo"}
_CHANGE = {"cambiar", "cambio", "cambiarlo", "editar", "modificar"}


def case_reply(text: str, *, orders: bool = False) -> Reply | None:
    """Traspaso si el mensaje es un reclamo o pide una persona. `orders`: también si quiere cancelar o cambiar."""
    listed = _words(text)
    words = set(listed)
    number = re.search(r"#\s*(\d{1,15})|pedido\s+(\d{1,15})", text.lower())
    if words & _CLAIM or _CLAIM_TEXT.search(" ".join(listed)):
        kind, answer = "reclamo", "Qué pena con lo que pasó. Ya le avisé a un encargado para que lo revise y te responda por aquí."
    elif words & _PERSON or (words & _TALK and words & {"persona", "alguien"}):
        kind, answer = "humano", None
    elif orders and words & _CANCEL:
        kind, answer = "cancelacion", "Listo, ya le avisé a un encargado que quieres cancelar. Te responde por aquí."
    elif orders and words & _CHANGE and words & {"pedido", "orden"}:
        kind, answer = "cambio", "Listo, ya le avisé a un encargado que quieres un cambio. Te responde por aquí."
    else:
        return None
    return Reply(
        text=answer, handoff=True, handoff_reason=text.strip()[:300], case_kind=kind,  # type: ignore[arg-type]
        order_number=int(number[1] or number[2]) if number else None,
    )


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
        if escalated := case_reply(turn.text):
            return escalated
        step, desk.memory.step = desk.memory.step, ""
        try:
            text = await self._change_order(turn, desk, step) or await self._answer(desk, turn.text.strip(), step)
        except InKitchen as exc:
            await desk.commit()
            return Reply(
                text=f"Tu pedido #{exc.order.number} {exc.why}, así que lo tiene que revisar un encargado. "
                "Ya le avisé y te responde por aquí.",
                handoff=True, handoff_reason=turn.text.strip()[:300], case_kind=exc.kind, order_number=exc.order.number,
            )
        except DeskError as exc:
            desk.memory.step = step
            text = str(exc)
        await desk.commit()
        return text if isinstance(text, Reply) else Reply(text=text)

    async def _change_order(self, turn: Turn, desk: OrderDesk, step: str) -> Reply | str | None:
        """"Quiero cambiar mi pedido": en la web lo edita el cliente; por WhatsApp no hay cómo, lo hace el equipo."""
        words = set(_words(turn.text))
        number = re.search(r"\d{1,15}", turn.text)
        if not (words & _CHANGE and words & {"pedido", "orden"}) or step == "confirm" or (desk.memory.cart and not number):
            return None
        active = [o for o in await desk.orders(20) if o.status not in ("entregado", "cancelado")]
        order = next((o for o in active if number and o.number == int(number[0])), None if number else next(iter(active), None))
        if order is None:
            return None
        if not order.customer_can_change:
            raise InKitchen(order, "cambio")
        if turn.instance != WEB:
            return Reply(
                text=f"Ya le avisé a un encargado que quieres cambiar tu pedido #{order.number}. Te responde por aquí.",
                handoff=True, handoff_reason=turn.text.strip()[:300], case_kind="cambio", order_number=order.number,
            )
        desk.shown = order
        return f"La cocina todavía no empieza tu pedido #{order.number}: ábrelo aquí y toca “Editar pedido”."

    async def _answer(self, desk: OrderDesk, text: str, step: str) -> str:
        words = set(_words(text))
        first = next(iter(_words(text)), "")
        m = desk.memory

        # ---------------- Órdenes que valen en cualquier momento ----------------
        if words & {"cancelar", "cancela", "cancelen"}:
            return await self._cancel(desk, text)
        if "vaciar" in words:
            m.cart = {}
            return await self._show_menu(desk, "Listo, empezamos de cero. ¿Qué te provoca?")
        if words & _PAYMENT and not m.cart and (order := await desk.ask_payment()):
            return PAYMENT_ANSWER[order.payment]
        if re.search(r"\bmis pedidos\b|\bmi pedido\b|\bestado\b", text.lower()) and not words & _CHECKOUT:
            return await self._orders(desk)
        if words & _MENU:
            desk.send_menu = True
            return await self._show_menu(desk, "Aquí va la carta. ¿Qué te provoca?")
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
                return "¿A qué dirección te lo llevamos? Si es apartamento o hay alguna seña para llegar, ponla también."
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
                return "¿Qué le cambiamos? Dime qué agrego o qué quito (“quitar limonada”). Si es la entrega, escribe “finalizar” y la corregimos."

        # ---------------- Productos ----------------
        products, unsure = find_products(text, await desk.menu())
        if products or unsure:
            return await self._change_cart(desk, products, unsure, remove=bool(words & _REMOVE))
        if found.name or found.address:
            await desk.save_customer(found.name, found.address)
        if words & _CHECKOUT or step or (m.cart and (found.name or found.address)):
            return await self._next(desk)
        return await self._welcome(desk, text)

    async def _welcome(self, desk: OrderDesk, text: str) -> str:
        """No pidió nada: saluda, se despide o preguntó algo que este agente no sabe."""
        orders, cart = await desk.orders(1), await desk.cart()
        words = set(_words(text))
        if words & _THANKS and "?" not in text:
            desk.options = ["Finalizar pedido", "Ver carta"] if cart.lines else []
            return "Con gusto. Tu pedido sigue aquí, sin confirmar todavía." if cart.lines else "¡Con gusto! Que estés bien."
        desk.options = [
            *(["Finalizar pedido"] if cart.lines else []), "Ver carta", *(["Repetir último pedido", "Mis pedidos"] if orders else []),
        ]
        example = "por ejemplo “2 hamburguesas y una limonada”"
        if not words & _GREETING or "?" in text and len(words) > 4:
            return f"Eso no te lo sé decir. Si quieres hablar con alguien del equipo, escribe “asesor”. Para pedir, dime qué quieres, {example}."
        part = re.search(r"buen[oa]s? (dia|tarde|noche)s?", " ".join(_words(text)))
        hello = {"dia": "¡Buenos días", "tarde": "¡Buenas tardes", "noche": "¡Buenas noches"}[part[1]] if part else "¡Hola"
        name = f", {desk.memory.name.split()[0]}" if desk.memory.name else ""
        return f"{hello}{name}! ¿Qué te provoca hoy? Escríbeme tu pedido como te salga, {example}."

    async def _show_menu(self, desk: OrderDesk, text: str) -> str:
        desk.products = await desk.menu()
        return text if desk.products else "Ahora mismo no tengo nada disponible, qué pena."

    async def _change_cart(
        self, desk: OrderDesk, products: list[tuple[Product, int]], unsure: list[Product], *, remove: bool
    ) -> str:
        for product, quantity in products:
            current = desk.memory.cart.get(product.id, 0)
            await desk.set_quantity(product.id, 0 if remove else current + quantity)
        desk.memory.step = ""
        if unsure:
            desk.products = unsure
        summary = (await desk.cart()).text()
        if desk.memory.cart:
            desk.options = ["Finalizar pedido", "Ver carta"]
        return f"{summary}\n\n¿Cuál de estos quieres?" if unsure else summary

    async def _repeat(self, desk: OrderDesk, last: Order) -> str:
        available = {p.id for p in await desk.menu()}
        cart: dict[int, int] = {}
        for i in last.items:  # tras una edición, un producto puede tener dos líneas con distinto precio
            if i.product_id in available:
                cart[i.product_id] = cart.get(i.product_id, 0) + i.quantity
        desk.memory.cart = cart
        if len(cart) < len({i.product_id for i in last.items}):
            desk.options = ["Finalizar pedido", "Ver carta"] if desk.memory.cart else ["Ver carta"]
            return f"De tu último pedido hay algo que hoy no tenemos.\n\n{(await desk.cart()).text()}"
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
            return await self._show_menu(desk, "Todavía no me has pedido nada. ¿Qué te provoca?")
        if not m.delivery:
            m.step, desk.options = "delivery", ["Domicilio", "Recoger en el local"]
            return "¿Va a domicilio o pasas a recoger?"
        if m.delivery == "domicilio" and not m.address_ok:
            if m.address:
                m.step, desk.options = "address_ok", ["Sí, a esa dirección", "Usar otra dirección"]
                return f"Ya tengo registrada esta dirección:\n{m.address}\n\n¿Te lo llevamos ahí?"
            m.step = "address"
            return "¿A qué dirección te lo llevamos? Si es apartamento o hay alguna seña para llegar, ponla también."
        if not m.name:
            m.step = "name"
            return "¿A nombre de quién va el pedido?"
        if not m.phone:
            m.step = "phone"
            return "¿Y a qué número de celular te contactamos?"
        m.step, cart = "confirm", await desk.quote()
        desk.options = ["Confirmar pedido", "Cambiar algo"]
        where = f"Domicilio: {m.address}" if m.delivery == "domicilio" else "Recoges en el local"
        return f"{cart.text()}\n{where}\nA nombre de {m.name}, {m.phone}\n\n¿Lo confirmo?"

    async def _place(self, desk: OrderDesk) -> str:
        m = desk.memory
        if not await desk.quote_is_current():
            return f"Tu pedido cambió, échale otra mirada.\n\n{await self._next(desk)}"
        order = await desk.place(m.delivery or "recoger")
        desk.options = ["Mis pedidos"]
        if desk.unpaid:
            return f"¡Listo, {order.customer_name.split()[0]}! Ya anoté tu pedido #{order.number}."
        return f"¡Listo! Quedó tu pedido #{order.number} por {money(order.total)}. Si quieres saber cómo va, me escribes."

    async def _orders(self, desk: OrderDesk) -> str:
        orders = await desk.orders()
        if not orders:
            return await self._show_menu(desk, "No te veo pedidos por aquí todavía. ¿Qué te provoca?")
        desk.options = ["Repetir último pedido", *(f"Cancelar pedido #{o.number}" for o in orders if o.customer_can_change)][:4]
        return "Tus pedidos:\n" + "\n".join(f"#{o.number}: {STATUS[o.status]}, {money(o.total)}" for o in orders)

    async def _cancel(self, desk: OrderDesk, text: str) -> str:
        if number := re.search(r"\d{1,15}", text):
            order = await desk.cancel(int(number[0]))
            desk.options = ["Ver carta"]
            return f"Cancelé tu pedido #{order.number}."
        open_orders = [o for o in await desk.orders() if o.customer_can_change]
        if open_orders:
            desk.options = [f"Cancelar pedido #{o.number}" for o in open_orders][:4]
            return "¿Cuál quieres cancelar?"
        if desk.memory.cart:
            desk.options = ["Vaciar", "Finalizar pedido"]
            return "Ese pedido todavía no está confirmado. ¿Lo borro?"
        if cooking := next((o for o in await desk.orders() if o.status not in ("entregado", "cancelado")), None):
            raise InKitchen(cooking, "cancelacion")
        return "No tienes pedidos que se puedan cancelar."
