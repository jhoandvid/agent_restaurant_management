"""Datos de la carta y de los pedidos. Los precios son enteros en pesos (sin decimales)."""

import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, model_validator

# por_pagar: espera que el equipo confirme el pago; todavía no entra a cocina ni cuenta como venta
OrderStatus = Literal["por_pagar", "nuevo", "preparando", "listo", "en_camino", "entregado", "cancelado"]
Delivery = Literal["domicilio", "recoger"]
# Vacío: el pedido no necesitaba pago anticipado
PaymentState = Literal["", "pendiente", "en_revision", "rechazado", "validado"]


def _clean_phone(value: object) -> object:
    """Mismo formato que WhatsApp: a un celular colombiano de 10 dígitos se le añade el 57."""
    if not isinstance(value, str):
        return value
    phone = re.sub(r"[\s()+.-]", "", value)
    return f"57{phone}" if re.fullmatch(r"3[0-9]{9}", phone) else phone


Name = Annotated[str, Field(min_length=1, max_length=80)]
Price = Annotated[int, Field(ge=0, le=100_000_000)]
# Ruta propia o URL http(s): nunca javascript: ni data:
ImageUrl = Annotated[str, Field(max_length=500, pattern=r"^(https?://|/static/)\S+$")]
Phone = Annotated[str, BeforeValidator(_clean_phone), Field(pattern=r"^[0-9]{7,15}$")]


class _Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class ProductIn(_Input):
    name: Name
    description: str = Field(default="", max_length=300)
    price: Price
    category: Name
    image_url: ImageUrl | None = None
    available: bool = True


class ProductPatch(_Input):
    """Solo se cambian los campos enviados."""

    name: Name = ""
    description: str = Field(default="", max_length=300)
    price: Price = 0
    category: Name = ""
    image_url: ImageUrl | None = None
    available: bool = True


class Product(BaseModel):
    id: int
    name: str
    description: str
    price: int
    category: str
    image_url: str | None
    available: bool


class OrderLineIn(_Input):
    product_id: int = Field(ge=1, le=2**63 - 1)
    quantity: int = Field(ge=1, le=50)


class OrderIn(_Input):
    customer_name: Name
    phone: Phone
    delivery: Delivery
    address: str = Field(default="", max_length=200)
    notes: str = Field(default="", max_length=300)
    items: list[OrderLineIn] = Field(min_length=1, max_length=50)
    # El total que vio el cliente. Nunca es lo que se cobra: solo se compara con el que calcula el servidor
    expected_total: int = Field(ge=0, le=2**63 - 1)

    @model_validator(mode="after")
    def _address_for_delivery(self) -> "OrderIn":
        if self.delivery == "domicilio" and not self.address:
            raise ValueError("La dirección es obligatoria para domicilio")
        return self


class OrderItemsIn(_Input):
    """Cómo debe quedar el pedido: lo que no venga se quita."""

    items: list[OrderLineIn] = Field(min_length=1, max_length=50)


class OrderLine(BaseModel):
    """Copia del producto al momento de pedir: no cambia si luego se edita la carta."""

    product_id: int
    name: str
    price: int
    quantity: int


def order_total(lines: list[OrderLine]) -> int:
    """El único lugar donde se suma un pedido: lo usan los agentes, el chat y la creación del pedido."""
    return sum(line.price * line.quantity for line in lines)


class OrderTracking(BaseModel):
    """Lo que ve el cliente con el enlace de su pedido (sin datos personales)."""

    id: str
    number: int
    status: OrderStatus
    delivery: Delivery
    items: list[OrderLine]
    total: int
    created_at: datetime
    payment: PaymentState = ""


class Order(OrderTracking):
    customer_name: str
    phone: str
    address: str
    notes: str
    payment_note: str = ""  # lo último que se le dijo al cliente sobre su pago

    @property
    def customer_can_change(self) -> bool:
        """Con dinero de por medio (pagado o en revisión) o en cocina, lo decide una persona. Igual a CAN_CHANGE (store.py)."""
        if self.status == "nuevo":
            return self.payment != "validado"
        return self.status == "por_pagar" and self.payment in ("pendiente", "rechazado")


class OrderFilter(BaseModel):
    """Filtros del panel. Los vacíos no filtran."""

    status: list[OrderStatus] = []
    phone: str = Field(default="", max_length=15)  # exacto: pedidos de un cliente
    q: str = Field(default="", max_length=80)
    since: AwareDatetime | None = None
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=10_000_000)


class OrderPage(BaseModel):
    items: list[Order]
    total: int
    # Pedidos por estado con la misma búsqueda y fecha, sin aplicar el filtro de estado
    counts: dict[OrderStatus, int]


class BotSettings(BaseModel):
    """Interruptor general del bot. Apagado, los mensajes entran igual y los atiende el equipo."""

    enabled: bool = True
    off_since: datetime | None = None


class Summary(BaseModel):
    active: int  # sin terminar, de cualquier fecha
    orders: int  # desde la fecha pedida, sin cancelados
    sales: int
    low_stock: int  # insumos en el mínimo o por debajo
    payments: int = 0  # comprobantes por revisar
    attention: int = 0  # conversaciones que esperan a una persona


class CustomerData(BaseModel):
    """Datos sacados de una conversación. Vacío = no se sabe (no borra lo guardado)."""

    name: str = ""
    address: str = ""


class CustomerPatch(_Input):
    """Corrección a mano desde el panel: solo cambia los campos enviados; vacío borra el dato."""

    name: str = Field(default="", max_length=80)
    address: str = Field(default="", max_length=200)


class Customer(CustomerData):
    """Se identifica por el teléfono; los pedidos son los hechos con ese mismo número."""

    phone: str
    whatsapp_name: str
    created_at: datetime
    last_message_at: datetime | None
    orders: int  # sin cancelados
    spent: int
    last_order_at: datetime | None


class CustomerFilter(BaseModel):
    q: str = Field(default="", max_length=80)
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=10_000_000)


class CustomerPage(BaseModel):
    items: list[Customer]
    total: int


class StatusIn(_Input):
    status: OrderStatus
