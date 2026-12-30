"""API del inventario: /api/admin/ingredients y /api/admin/products/{id}/recipe."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

from .inventory import (
    DuplicateName, Ingredient, IngredientIn, IngredientPatch, Inventory, InventoryPage, Movement, MovementIn, RecipeIn,
    RecipeItem, UnknownIngredient,
)


def _inventory(request: Request) -> Inventory:
    return request.app.state.shop.inventory


Stock = Annotated[Inventory, Depends(_inventory)]
Id = Annotated[int, Path(ge=1, le=2**63 - 1)]

NOT_FOUND = HTTPException(status_code=404, detail="No existe")
DUPLICATE = HTTPException(status_code=409, detail="Ya hay un insumo con ese nombre.")


def add_inventory_routes(admin: APIRouter) -> None:
    @admin.get("/ingredients")
    async def list_ingredients(stock: Stock) -> InventoryPage:
        return await stock.page()

    @admin.post("/ingredients", status_code=201)
    async def add_ingredient(body: IngredientIn, stock: Stock) -> Ingredient:
        try:
            return await stock.add(body)
        except DuplicateName as exc:
            raise DUPLICATE from exc

    @admin.patch("/ingredients/{ingredient_id}")
    async def update_ingredient(ingredient_id: Id, body: IngredientPatch, stock: Stock) -> Ingredient:
        try:
            item = await stock.update(ingredient_id, body.model_dump(exclude_unset=True))
        except DuplicateName as exc:
            raise DUPLICATE from exc
        if item is None:
            raise NOT_FOUND
        return item

    @admin.delete("/ingredients/{ingredient_id}", status_code=204)
    async def delete_ingredient(ingredient_id: Id, stock: Stock) -> None:
        if not await stock.delete(ingredient_id):
            raise NOT_FOUND

    @admin.get("/ingredients/{ingredient_id}/movements")
    async def list_movements(
        ingredient_id: Id, stock: Stock, limit: Annotated[int, Query(ge=1, le=200)] = 30
    ) -> list[Movement]:
        return await stock.movements(ingredient_id, limit)

    @admin.post("/ingredients/{ingredient_id}/movements", status_code=201)
    async def add_movement(ingredient_id: Id, body: MovementIn, stock: Stock) -> Ingredient:
        item = await stock.move(ingredient_id, body)
        if item is None:
            raise NOT_FOUND
        return item

    @admin.get("/products/{product_id}/recipe")
    async def get_recipe(product_id: Id, stock: Stock) -> list[RecipeItem]:
        return await stock.recipe(product_id)

    @admin.put("/products/{product_id}/recipe", status_code=204)
    async def set_recipe(product_id: Id, body: RecipeIn, stock: Stock) -> None:
        try:
            found = await stock.set_recipe(product_id, body.items)
        except UnknownIngredient as exc:
            raise HTTPException(status_code=409, detail="Un insumo de la receta ya no existe.") from exc
        if not found:
            raise NOT_FOUND
