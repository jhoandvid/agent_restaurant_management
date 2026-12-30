"""Web y API del restaurante.

Público:  /  ·  /pedidos  ·  /pedido/{id}  ·  GET /api/store  ·  GET /api/products  ·  GET y POST /api/orders  ·  GET /api/orders/{id}
Personal: /panel  ·  /api/admin/*  (header X-API-Key; el inventario está en inventory_routes.py)
"""

import logging
from collections.abc import Callable
from pathlib import Path as FilePath
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import AwareDatetime

from .desk import DeskError, InKitchen, OrderDesk
from .inventory_routes import add_inventory_routes
from .models import (
    Customer, CustomerFilter, CustomerPage, CustomerPatch, Order, OrderFilter, OrderIn, OrderItemsIn, OrderPage, OrderTracking,
    Product, ProductIn, ProductPatch, StatusIn, Summary,
)
from .session import WEB, current_visitor, ensure_visitor
from .store import ProductsUnavailable, ShopStore, TotalChanged

log = logging.getLogger(__name__)

# Lo genera "make web" (o el Dockerfile) a partir de frontend/
WEB_DIR = FilePath(__file__).parent.parent / "web" / "dist"
MAX_IMAGE_BYTES = 5 * 1024 * 1024
PAGE_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' https: http: blob:; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",
}

ProductId = Annotated[int, Path(ge=1, le=2**63 - 1)]


def _shop(request: Request) -> ShopStore:
    return request.app.state.shop


Shop = Annotated[ShopStore, Depends(_shop)]


def file_type(data: bytes) -> str | None:
    """Mira el contenido, no lo que declare el navegador (un SVG podría traer scripts)."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    return None


async def read_upload(request: Request, what: str) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail=f"{what} no puede pesar más de 5 MB")
    return bytes(data)


def _found[T](value: T | None) -> T:
    if value is None:
        raise HTTPException(status_code=404, detail="No existe")
    return value


async def own_order(request: Request, order_id: str) -> tuple[OrderDesk, Order]:
    """El pedido, solo si se hizo en este navegador: tener el enlace sirve para verlo, no para cambiarlo."""
    key = current_visitor(request)
    if key:
        desk = await OrderDesk.open(_shop(request), key)
        for order in await desk.orders(20):
            if order.id == order_id:
                return desk, order
    raise HTTPException(status_code=403, detail="Solo se puede cambiar desde el navegador donde se hizo el pedido.")


def _conflict(exc: DeskError) -> HTTPException:
    return HTTPException(status_code=409, detail={"message": str(exc), "in_kitchen": isinstance(exc, InKitchen)})


def create_router(restaurant_name: str, require_api_key: Callable[..., None]) -> APIRouter:
    router = APIRouter()
    admin = APIRouter(prefix="/api/admin", dependencies=[Depends(require_api_key)])

    # ---------------- Páginas (React decide qué mostrar según la ruta) ----------------
    @router.get("/")
    @router.get("/pedidos")
    @router.get("/pedido/{path:path}")
    @router.get("/panel")
    @router.get("/panel/{path:path}")
    async def page() -> Response:
        index = WEB_DIR / "index.html"
        if not index.is_file():
            return PlainTextResponse("Falta compilar la web: ejecuta make web", status_code=503)
        return FileResponse(index, headers=PAGE_HEADERS)

    # ---------------- API pública ----------------
    @router.get("/api/store")
    async def store_info(request: Request) -> dict[str, Any]:
        chat = getattr(request.app.state, "web_chat", None)
        return {"name": restaurant_name, "chat": bool(chat and chat.agent)}

    @router.get("/api/products")
    async def list_products(shop: Shop) -> list[Product]:
        return await shop.products(only_available=True)

    @router.get("/api/products/{product_id}/image")
    async def product_image(product_id: ProductId, shop: Shop) -> Response:
        mime, data = _found(await shop.image(product_id))
        return Response(
            data,
            media_type=mime,
            headers={"Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"},
        )

    @router.post("/api/orders", status_code=201, response_model=OrderTracking)
    async def create_order(body: OrderIn, shop: Shop, request: Request, response: Response) -> Any:
        key = ensure_visitor(request, response)
        try:
            order = await shop.create_order(body, (WEB, key))
        except ProductsUnavailable as exc:
            raise HTTPException(
                status_code=409,
                detail={"message": "Hay productos que ya no están disponibles", "product_ids": exc.product_ids},
            ) from exc
        except TotalChanged as exc:
            raise HTTPException(
                status_code=409,
                detail={"message": "El total cambió. Revísalo antes de enviar el pedido.", "total": exc.total},
            ) from exc
        try:
            # El navegador recuerda los datos para el próximo pedido y para el chat
            await (await OrderDesk.open(shop, key)).remember(order)
        except Exception:  # el pedido ya está hecho
            log.exception("No se pudo guardar la sesión web")
        return order

    @router.get("/api/orders", response_model=list[OrderTracking])
    async def my_orders(shop: Shop, request: Request, response: Response) -> Any:
        """Últimos pedidos hechos en este navegador (cookie). Nunca por teléfono: la web no comprueba de quién es."""
        response.headers["Cache-Control"] = "no-store"
        key = current_visitor(request)
        return await (await OrderDesk.open(shop, key)).orders(20) if key else []

    @router.get("/api/orders/{order_id}", response_model=OrderTracking)
    async def track_order(order_id: str, shop: Shop) -> Any:
        return _found(await shop.order(order_id))

    @router.patch("/api/orders/{order_id}", response_model=OrderTracking)
    async def edit_own_order(order_id: str, body: OrderItemsIn, request: Request) -> Any:
        desk, order = await own_order(request, order_id)
        try:
            return await desk.edit(order.number, body.items)
        except DeskError as exc:
            raise _conflict(exc) from exc

    @router.post("/api/orders/{order_id}/cancel", response_model=OrderTracking)
    async def cancel_own_order(order_id: str, request: Request) -> Any:
        desk, order = await own_order(request, order_id)
        try:
            return await desk.cancel(order.number)
        except DeskError as exc:
            raise _conflict(exc) from exc

    # ---------------- API del personal ----------------
    @admin.get("/products")
    async def all_products(shop: Shop) -> list[Product]:
        return await shop.products()

    @admin.post("/products", status_code=201)
    async def add_product(body: ProductIn, shop: Shop) -> Product:
        return await shop.add_product(body)

    @admin.patch("/products/{product_id}")
    async def update_product(product_id: ProductId, body: ProductPatch, shop: Shop) -> Product:
        return _found(await shop.update_product(product_id, body.model_dump(exclude_unset=True)))

    @admin.delete("/products/{product_id}", status_code=204)
    async def delete_product(product_id: ProductId, shop: Shop) -> None:
        if not await shop.delete_product(product_id):
            raise HTTPException(status_code=404, detail="No existe")

    @admin.put("/products/{product_id}/image")
    async def upload_image(product_id: ProductId, request: Request, shop: Shop) -> Product:
        """El cuerpo es el archivo tal cual (JPG, PNG o WebP)."""
        data = await read_upload(request, "La foto")
        mime = file_type(data)
        if mime is None or not mime.startswith("image/"):
            raise HTTPException(status_code=415, detail="La foto debe ser JPG, PNG o WebP")
        return _found(await shop.set_image(product_id, mime, data))

    @admin.get("/orders")
    async def list_orders(shop: Shop, filters: Annotated[OrderFilter, Query()]) -> OrderPage:
        return await shop.orders(filters)

    @admin.get("/summary")
    async def summary(shop: Shop, since: AwareDatetime, request: Request) -> Summary:
        """Ventas y pedidos desde una fecha (el panel envía el inicio del día)."""
        from ..conversation.routes import attention_count  # aquí: conversation importa shop

        summary = await shop.summary(since)
        summary.attention = await attention_count(request)
        return summary

    @admin.patch("/orders/{order_id}")
    async def update_order(order_id: str, body: StatusIn, shop: Shop) -> Order:
        _found(await shop.order(order_id))
        order = await shop.set_status(order_id, body.status)
        if order is None:
            raise HTTPException(status_code=409, detail="Primero valida el pago: así el pedido entra a cocina.")
        return order

    @admin.get("/customers")
    async def list_customers(shop: Shop, filters: Annotated[CustomerFilter, Query()]) -> CustomerPage:
        return await shop.customers(filters)

    @admin.patch("/customers/{phone}")
    async def update_customer(phone: str, body: CustomerPatch, shop: Shop) -> Customer:
        return _found(await shop.update_customer(phone, body.model_dump(exclude_unset=True)))

    add_inventory_routes(admin)
    router.include_router(admin)
    return router
