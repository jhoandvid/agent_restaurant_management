"""Inventario de materia prima: insumos, movimientos y recetas.

Las existencias solo cambian con un movimiento, así siempre se sabe por qué. Un pedido descuenta los insumos de sus
recetas al empezar a prepararse. Pueden quedar en negativo: vender no se bloquea por un conteo desactualizado.
"""

from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Protocol

import asyncpg
from pydantic import BaseModel, Field, PlainSerializer, model_validator

from .models import Name, Order, OrderLine, _Input
from .seed import DEMO_INGREDIENTS, DEMO_RECIPES

Unit = Literal["g", "kg", "ml", "l", "unidad"]
MovementKind = Literal["compra", "merma", "conteo", "consumo", "devolucion"]

_number = PlainSerializer(float, return_type=float, when_used="json")
Decimal3 = Annotated[Decimal, _number]
Quantity = Annotated[Decimal, Field(ge=0, le=10_000_000, decimal_places=3), _number]
Cost = Annotated[Decimal, Field(ge=0, le=100_000_000, decimal_places=2), _number]

# Estados en los que la comida ya se está haciendo o se hizo. Cancelar después no devuelve lo gastado
IN_KITCHEN = ("preparando", "listo", "en_camino", "entregado")

SCHEMA = """
CREATE TABLE IF NOT EXISTS ingredients (
    id        BIGSERIAL PRIMARY KEY,
    name      TEXT           NOT NULL,
    category  TEXT           NOT NULL,
    unit      TEXT           NOT NULL,
    stock     NUMERIC(20, 3) NOT NULL DEFAULT 0,
    min_stock NUMERIC(20, 3) NOT NULL DEFAULT 0,
    cost      NUMERIC(20, 2) NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS ingredients_name_idx ON ingredients (lower(name));
CREATE TABLE IF NOT EXISTS recipe_items (
    product_id    BIGINT         NOT NULL REFERENCES products (id) ON DELETE CASCADE,
    ingredient_id BIGINT         NOT NULL REFERENCES ingredients (id) ON DELETE CASCADE,
    quantity      NUMERIC(20, 3) NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (product_id, ingredient_id)
);
CREATE TABLE IF NOT EXISTS stock_movements (
    id            BIGSERIAL PRIMARY KEY,
    ingredient_id BIGINT         NOT NULL REFERENCES ingredients (id) ON DELETE CASCADE,
    kind          TEXT           NOT NULL,
    quantity      NUMERIC(20, 3) NOT NULL,
    stock_after   NUMERIC(20, 3) NOT NULL,
    note          TEXT           NOT NULL DEFAULT '',
    order_number  BIGINT,
    created_at    TIMESTAMPTZ    NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS stock_movements_ingredient_idx ON stock_movements (ingredient_id, id DESC);
CREATE INDEX IF NOT EXISTS stock_movements_order_idx ON stock_movements (order_number);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS stock_used BOOLEAN NOT NULL DEFAULT false;
"""


class IngredientIn(_Input):
    name: Name
    category: Name
    unit: Unit
    min_stock: Quantity = Decimal(0)
    cost: Cost = Decimal(0)
    stock: Quantity = Decimal(0)  # existencias iniciales


class IngredientPatch(_Input):
    """Solo cambia lo enviado. La unidad no se cambia: alteraría las recetas y el historial."""

    name: Name = ""
    category: Name = ""
    min_stock: Quantity = Decimal(0)
    cost: Cost = Decimal(0)


class Ingredient(BaseModel):
    id: int
    name: str
    category: str
    unit: Unit
    stock: Decimal3
    min_stock: Decimal3
    cost: Decimal3  # por unidad, según la última compra


class InventoryPage(BaseModel):
    items: list[Ingredient]
    without_recipe: list[str]  # productos de la carta que no descuentan nada


class MovementIn(_Input):
    """compra y merma: cuánto entra o se pierde. conteo: cuánto hay de verdad."""

    kind: Literal["compra", "merma", "conteo"]
    quantity: Quantity
    total_cost: Cost | None = None  # solo compra: lo pagado; actualiza el costo por unidad
    note: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def _coherent(self) -> "MovementIn":
        if self.kind != "conteo" and not self.quantity:
            raise ValueError("La cantidad debe ser mayor que cero")
        if self.kind != "compra" and self.total_cost is not None:
            raise ValueError("Solo una compra lleva costo")
        return self


class Movement(BaseModel):
    id: int
    kind: MovementKind
    quantity: Decimal3  # con signo
    stock_after: Decimal3
    note: str
    order_number: int | None
    created_at: datetime


class RecipeItem(_Input):
    ingredient_id: int = Field(ge=1, le=2**63 - 1)
    quantity: Annotated[Quantity, Field(gt=0)]  # por cada unidad vendida


class RecipeIn(_Input):
    items: list[RecipeItem] = Field(max_length=50)

    @model_validator(mode="after")
    def _no_repeats(self) -> "RecipeIn":
        if len({i.ingredient_id for i in self.items}) != len(self.items):
            raise ValueError("Hay insumos repetidos")
        return self


class DuplicateName(Exception):
    pass


class UnknownIngredient(Exception):
    pass


class Inventory(Protocol):
    async def page(self) -> InventoryPage: ...
    async def low_count(self) -> int: ...
    async def add(self, data: IngredientIn) -> Ingredient: ...
    async def update(self, ingredient_id: int, changes: dict[str, Any]) -> Ingredient | None: ...
    async def delete(self, ingredient_id: int) -> bool: ...
    async def move(self, ingredient_id: int, data: MovementIn) -> Ingredient | None: ...
    async def movements(self, ingredient_id: int, limit: int) -> list[Movement]: ...
    async def recipe(self, product_id: int) -> list[RecipeItem]: ...
    async def set_recipe(self, product_id: int, items: list[RecipeItem]) -> bool: ...


def _delta(data: MovementIn, stock: Decimal) -> Decimal:
    return {"compra": data.quantity, "merma": -data.quantity, "conteo": data.quantity - stock}[data.kind]


def _unit_cost(data: MovementIn) -> Decimal | None:
    return round(data.total_cost / data.quantity, 2) if data.total_cost is not None else None


def _usage(lines: list[OrderLine], recipes: Mapping[int, list[RecipeItem]]) -> dict[int, Decimal]:
    used: dict[int, Decimal] = defaultdict(Decimal)
    for line in lines:
        for item in recipes.get(line.product_id, []):
            used[item.ingredient_id] += item.quantity * line.quantity
    return used


class PostgresInventory:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def create_tables(self, conn: Any) -> None:
        is_new = await conn.fetchval("SELECT to_regclass('ingredients') IS NULL")
        await conn.execute(SCHEMA)
        if not is_new:
            return
        ids = {}
        for data in DEMO_INGREDIENTS:
            ids[data["name"]] = (await self._insert(conn, IngredientIn(**data))).id
        for product, recipe in DEMO_RECIPES.items():
            await conn.executemany(
                "INSERT INTO recipe_items SELECT id, $2, $3 FROM products WHERE name = $1 ON CONFLICT DO NOTHING",
                [(product, ids[name], Decimal(str(quantity))) for name, quantity in recipe.items()],
            )

    async def page(self) -> InventoryPage:
        rows = await self.pool.fetch("SELECT * FROM ingredients ORDER BY lower(category), lower(name)")
        missing = await self.pool.fetch(
            "SELECT name FROM products p WHERE available AND NOT EXISTS "
            "(SELECT FROM recipe_items r WHERE r.product_id = p.id) ORDER BY name"
        )
        return InventoryPage(items=[Ingredient(**r) for r in rows], without_recipe=[r["name"] for r in missing])

    async def low_count(self) -> int:
        return await self.pool.fetchval("SELECT count(*) FROM ingredients WHERE stock <= min_stock")

    async def _insert(self, conn: Any, data: IngredientIn) -> Ingredient:
        try:
            row = await conn.fetchrow(
                "INSERT INTO ingredients (name, category, unit, min_stock, cost) VALUES ($1, $2, $3, $4, $5) RETURNING *",
                data.name, data.category, data.unit, data.min_stock, data.cost,
            )
        except asyncpg.UniqueViolationError as exc:
            raise DuplicateName from exc
        if data.stock:
            row = await self._apply(conn, row["id"], "conteo", data.stock, note="Existencias iniciales")
        return Ingredient(**row)

    async def add(self, data: IngredientIn) -> Ingredient:
        async with self.pool.acquire() as conn, conn.transaction():
            return await self._insert(conn, data)

    async def update(self, ingredient_id: int, changes: dict[str, Any]) -> Ingredient | None:
        columns = [c for c in IngredientPatch.model_fields if c in changes]
        assignments = ", ".join(f"{c} = ${i}" for i, c in enumerate(columns, start=2)) or "id = id"
        try:
            row = await self.pool.fetchrow(
                f"UPDATE ingredients SET {assignments} WHERE id = $1 RETURNING *",
                ingredient_id, *(changes[c] for c in columns),
            )
        except asyncpg.UniqueViolationError as exc:
            raise DuplicateName from exc
        return Ingredient(**row) if row else None

    async def delete(self, ingredient_id: int) -> bool:
        return await self.pool.fetchval("DELETE FROM ingredients WHERE id = $1 RETURNING id", ingredient_id) is not None

    async def _apply(
        self, conn: Any, ingredient_id: int, kind: MovementKind, delta: Decimal,
        *, cost: Decimal | None = None, note: str = "", order_number: int | None = None,
    ) -> Any:
        """Único lugar donde cambian las existencias. Requiere una transacción."""
        row = await conn.fetchrow(
            "UPDATE ingredients SET stock = stock + $2, cost = coalesce($3, cost) WHERE id = $1 RETURNING *",
            ingredient_id, delta, cost,
        )
        if row:
            await conn.execute(
                "INSERT INTO stock_movements (ingredient_id, kind, quantity, stock_after, note, order_number) "
                "VALUES ($1, $2, $3, $4, $5, $6)",
                ingredient_id, kind, delta, row["stock"], note, order_number,
            )
        return row

    async def move(self, ingredient_id: int, data: MovementIn) -> Ingredient | None:
        async with self.pool.acquire() as conn, conn.transaction():
            stock = await conn.fetchval("SELECT stock FROM ingredients WHERE id = $1 FOR UPDATE", ingredient_id)
            if stock is None:
                return None
            row = await self._apply(
                conn, ingredient_id, data.kind, _delta(data, stock), cost=_unit_cost(data), note=data.note
            )
        return Ingredient(**row)

    async def movements(self, ingredient_id: int, limit: int) -> list[Movement]:
        rows = await self.pool.fetch(
            "SELECT * FROM stock_movements WHERE ingredient_id = $1 ORDER BY id DESC LIMIT $2", ingredient_id, limit
        )
        return [Movement(**r) for r in rows]

    async def recipe(self, product_id: int) -> list[RecipeItem]:
        rows = await self.pool.fetch(
            "SELECT ingredient_id, quantity FROM recipe_items WHERE product_id = $1 ORDER BY ingredient_id", product_id
        )
        return [RecipeItem(**r) for r in rows]

    async def set_recipe(self, product_id: int, items: list[RecipeItem]) -> bool:
        async with self.pool.acquire() as conn, conn.transaction():
            # El bloqueo evita mezclar dos recetas guardadas a la vez
            if not await conn.fetchval("SELECT id FROM products WHERE id = $1 FOR UPDATE", product_id):
                return False
            await conn.execute("DELETE FROM recipe_items WHERE product_id = $1", product_id)
            try:
                await conn.executemany(
                    "INSERT INTO recipe_items (product_id, ingredient_id, quantity) VALUES ($1, $2, $3)",
                    [(product_id, i.ingredient_id, i.quantity) for i in items],
                )
            except asyncpg.ForeignKeyViolationError as exc:
                raise UnknownIngredient from exc
        return True

    async def order_changed(self, conn: Any, order: Order, stock_used: bool) -> None:
        """Descuenta al entrar a cocina y devuelve si el pedido vuelve a "nuevo". Va en la transacción del estado."""
        if order.status in IN_KITCHEN and not stock_used:
            recipes: dict[int, list[RecipeItem]] = defaultdict(list)
            for r in await conn.fetch(
                "SELECT * FROM recipe_items WHERE product_id = ANY($1::bigint[])", [i.product_id for i in order.items]
            ):
                recipes[r["product_id"]].append(RecipeItem(ingredient_id=r["ingredient_id"], quantity=r["quantity"]))
            changes = {i: -quantity for i, quantity in _usage(order.items, recipes).items()}
            kind: MovementKind = "consumo"
        elif order.status == "nuevo" and stock_used:
            rows = await conn.fetch(
                "SELECT ingredient_id, -sum(quantity) AS quantity FROM stock_movements WHERE order_number = $1 GROUP BY 1",
                order.number,
            )
            changes = {r["ingredient_id"]: r["quantity"] for r in rows if r["quantity"]}
            kind = "devolucion"
        else:
            return
        # Siempre en el mismo orden: dos pedidos a la vez no se bloquean entre sí
        for ingredient_id in sorted(changes):
            await self._apply(conn, ingredient_id, kind, changes[ingredient_id], order_number=order.number)
        await conn.execute("UPDATE orders SET stock_used = $2 WHERE id = $1", order.id, kind == "consumo")


class MemoryInventory:
    """Para pruebas o si no hay DATABASE_URL. `products` es el mismo diccionario que usa MemoryShop."""

    def __init__(self, products: dict[int, Any]) -> None:
        self._products = products
        self._items: dict[int, Ingredient] = {}
        self._movements: list[tuple[int, Movement]] = []
        self._recipes: dict[int, list[RecipeItem]] = {}
        self._used: set[int] = set()
        self._next_id = 1
        ids = {data["name"]: self._insert(IngredientIn(**data)).id for data in DEMO_INGREDIENTS}
        for product in products.values():
            self._recipes[product.id] = [
                RecipeItem(ingredient_id=ids[name], quantity=quantity)
                for name, quantity in DEMO_RECIPES.get(product.name, {}).items()
            ]

    async def page(self) -> InventoryPage:
        items = sorted(self._items.values(), key=lambda i: (i.category.lower(), i.name.lower()))
        missing = sorted(p.name for p in self._products.values() if p.available and not self._recipes.get(p.id))
        return InventoryPage(items=items, without_recipe=missing)

    async def low_count(self) -> int:
        return sum(i.stock <= i.min_stock for i in self._items.values())

    def _check_name(self, name: str, own_id: int | None = None) -> None:
        if any(i.name.lower() == name.lower() and i.id != own_id for i in self._items.values()):
            raise DuplicateName

    def _insert(self, data: IngredientIn) -> Ingredient:
        self._check_name(data.name)
        item = Ingredient(id=self._next_id, **data.model_dump(exclude={"stock"}), stock=Decimal(0))
        self._items[item.id] = item
        self._next_id += 1
        return self._apply(item.id, "conteo", data.stock, note="Existencias iniciales") if data.stock else item

    async def add(self, data: IngredientIn) -> Ingredient:
        return self._insert(data)

    async def update(self, ingredient_id: int, changes: dict[str, Any]) -> Ingredient | None:
        if ingredient_id not in self._items:
            return None
        self._check_name(changes.get("name", ""), ingredient_id)
        self._items[ingredient_id] = self._items[ingredient_id].model_copy(update=changes)
        return self._items[ingredient_id]

    async def delete(self, ingredient_id: int) -> bool:
        self._movements = [m for m in self._movements if m[0] != ingredient_id]
        self._recipes = {p: [i for i in r if i.ingredient_id != ingredient_id] for p, r in self._recipes.items()}
        return self._items.pop(ingredient_id, None) is not None

    def _apply(
        self, ingredient_id: int, kind: MovementKind, delta: Decimal,
        *, cost: Decimal | None = None, note: str = "", order_number: int | None = None,
    ) -> Ingredient:
        old = self._items[ingredient_id]
        item = old.model_copy(update={"stock": old.stock + delta, "cost": old.cost if cost is None else cost})
        self._items[ingredient_id] = item
        self._movements.append((ingredient_id, Movement(
            id=len(self._movements) + 1, kind=kind, quantity=delta, stock_after=item.stock, note=note,
            order_number=order_number, created_at=datetime.now(UTC),
        )))
        return item

    async def move(self, ingredient_id: int, data: MovementIn) -> Ingredient | None:
        if ingredient_id not in self._items:
            return None
        delta = _delta(data, self._items[ingredient_id].stock)
        return self._apply(ingredient_id, data.kind, delta, cost=_unit_cost(data), note=data.note)

    async def movements(self, ingredient_id: int, limit: int) -> list[Movement]:
        return [m for i, m in reversed(self._movements) if i == ingredient_id][:limit]

    async def recipe(self, product_id: int) -> list[RecipeItem]:
        return self._recipes.get(product_id, [])

    async def set_recipe(self, product_id: int, items: list[RecipeItem]) -> bool:
        if product_id not in self._products:
            return False
        if any(i.ingredient_id not in self._items for i in items):
            raise UnknownIngredient
        self._recipes[product_id] = items
        return True

    def order_changed(self, order: Order) -> None:
        if order.status in IN_KITCHEN and order.number not in self._used:
            self._used.add(order.number)
            for ingredient_id, quantity in _usage(order.items, self._recipes).items():
                self._apply(ingredient_id, "consumo", -quantity, order_number=order.number)
        elif order.status == "nuevo" and order.number in self._used:
            self._used.discard(order.number)
            net: dict[int, Decimal] = defaultdict(Decimal)
            for ingredient_id, m in self._movements:
                if m.order_number == order.number:
                    net[ingredient_id] -= m.quantity
            for ingredient_id, quantity in net.items():
                if quantity:
                    self._apply(ingredient_id, "devolucion", quantity, order_number=order.number)
