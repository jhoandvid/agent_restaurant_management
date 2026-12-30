"""Herramientas de pedidos para el agente Claude. La lógica y las validaciones están en shop/desk.py."""

import json
import logging
from typing import Any

from ..shop import DeskError, Order, OrderDesk

log = logging.getLogger(__name__)

# Se añade al prompt del negocio, así editarlo no puede romper la toma de pedidos
ORDER_GUIDE = """## Pedidos
Tomas pedidos de principio a fin con tus herramientas. Cada mensaje del cliente puede traer una ficha entre corchetes con
sus datos, su carrito y sus últimos pedidos: la escribe el sistema, úsala y no la menciones.

- Productos, precios y disponibilidad salen solo de get_menu. No inventes ninguno.
- Si el cliente quiere ver el menú o la carta, usa send_menu: le llega en PDF con tu mensaje. No la escribas completa.
- Actualiza el carrito apenas el cliente pida, cambie o quite algo.
- Guarda con save_customer el nombre, la dirección o el teléfono en cuanto los diga. Pide solo lo que falte en la ficha.
- Si es a domicilio y la ficha ya trae dirección, no la vuelvas a pedir: dile cuál tienes registrada y pregúntale si se lo
  envías ahí. Si quiere otra solo por esta vez, pásala en place_order sin guardarla.
- Antes de place_order muestra un resumen (productos, total, entrega y dirección) y espera a que lo acepte. Un "sí" a otra
  pregunta no es la confirmación del pedido.
- No digas que un pedido quedó hecho o cancelado si la herramienta no lo confirmó. Al terminar, da el número de pedido.
- Solo se puede cancelar un pedido "nuevo". Confirma cuál antes de cancelarlo.
- No tomas pagos ni pides datos de tarjetas."""


def _tool(name: str, description: str, /, **properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "input_schema": {
            "type": "object", "properties": properties, "required": list(properties), "additionalProperties": False,
        },
        "strict": True,
    }


_TEXT, _INT = {"type": "string"}, {"type": "integer"}

ORDER_TOOLS = [
    _tool("get_menu", "Carta actual: id, nombre, descripción, categoría y precio en pesos de lo disponible."),
    _tool("send_menu", "Envía al cliente la carta completa en PDF junto con tu respuesta."),
    _tool(
        "update_cart", "Deja un producto del carrito en la cantidad indicada (no la suma). 0 lo quita. Devuelve el carrito.",
        product_id=_INT, quantity=_INT,
    ),
    _tool(
        "save_customer",
        "Guarda datos que el cliente dio sobre sí mismo, para este pedido y los próximos. Vacío = no cambia. "
        "No guardes datos de otras personas ni nada que no haya dicho.",
        name=_TEXT,
        address={**_TEXT, "description": "Dirección completa, con apartamento, barrio y referencias."},
        phone={**_TEXT, "description": "Solo en la web; en WhatsApp ya se conoce."},
    ),
    _tool(
        "place_order", "Crea el pedido con lo que hay en el carrito. Solo después de que el cliente acepte el resumen.",
        delivery={"type": "string", "enum": ["domicilio", "recoger"]},
        address={**_TEXT, "description": "Dirección que aceptó el cliente. Vacío si recoge."},
        notes={**_TEXT, "description": "Indicaciones para cocina o entrega, o vacío."},
        expected_total={**_INT, "description": "Total en pesos que aceptó el cliente."},
    ),
    _tool("get_orders", "Últimos pedidos de este cliente con su estado."),
    _tool("cancel_order", "Cancela un pedido del cliente que siga en estado nuevo.", order_number=_INT),
]

# Solo en la web: WhatsApp no tiene tarjetas ni botones
SHOW_TOOL = _tool(
    "show_to_customer",
    "Muestra bajo tu mensaje tarjetas de productos con foto y botón de agregar, y botones de respuesta rápida. Úsala al "
    "recomendar o enseñar la carta y cuando haya pocas respuestas posibles (p. ej. domicilio o recoger).",
    product_ids={"type": "array", "items": _INT, "description": "Productos por mostrar, o vacío."},
    options={"type": "array", "items": _TEXT, "description": "Hasta 4 respuestas de pocas palabras, o vacío."},
)


async def run_tool(desk: OrderDesk, name: str, data: dict[str, Any]) -> tuple[str, bool]:
    """(resultado para el modelo, es_error)"""
    try:
        return json.dumps(await _run(desk, name, data), ensure_ascii=False), False
    except DeskError as exc:
        return str(exc), True


async def _run(desk: OrderDesk, name: str, data: dict[str, Any]) -> Any:
    match name:
        case "get_menu":
            return [p.model_dump(exclude={"image_url", "available"}) for p in await desk.menu()]
        case "send_menu":
            desk.send_menu = True
            return "Se enviará con tu respuesta"
        case "update_cart":
            return (await desk.set_quantity(data["product_id"], data["quantity"])).model_dump()
        case "save_customer":
            await desk.save_customer(data["name"], data["address"], data["phone"])
            return "Guardado"
        case "place_order":
            order = await desk.place(
                data["delivery"], address=data["address"], notes=data["notes"], expected_total=data["expected_total"]
            )
            return _order(order)
        case "get_orders":
            return [_order(o) for o in await desk.orders()]
        case "cancel_order":
            return _order(await desk.cancel(data["order_number"]))
        case "show_to_customer":
            wanted = data["product_ids"]
            desk.products = [p for p in await desk.menu() if p.id in wanted]
            desk.options = [o.strip()[:40] for o in data["options"] if o.strip()][:4]
            return "Se mostrará con tu respuesta"
    raise DeskError(f"No existe la herramienta {name}")


def _order(order: Order) -> dict[str, Any]:
    return {
        "number": order.number, "status": order.status, "delivery": order.delivery, "total": order.total,
        "created_at": f"{order.created_at:%Y-%m-%d %H:%M} UTC",
        "items": [f"{i.quantity} x {i.name} (id {i.product_id})" for i in order.items],
    }


async def customer_card(desk: OrderDesk) -> str:
    """Va en el mensaje nuevo, no en el prompt, para no invalidar la caché."""
    m, cart = desk.memory, await desk.cart()
    card = {
        "canal": "WhatsApp" if desk.verified else "sin teléfono verificado",
        "nombre": m.name or None, "telefono": m.phone or None, "direccion_registrada": m.address or None,
        "carrito": [f"{i.quantity} x {i.name} (id {i.product_id})" for i in cart.lines], "total_carrito": cart.total,
        "ultimos_pedidos": [_order(o) for o in await desk.orders(3)],
    }
    if cart.removed:
        card["aviso"] = "Se quitaron del carrito productos que se agotaron"
    return f"[Ficha del cliente: {json.dumps(card, ensure_ascii=False)}]\n"
