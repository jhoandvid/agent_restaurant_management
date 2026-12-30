"""Corre en memoria y, si se define TEST_DATABASE_URL (base vacía y desechable), también en Postgres."""

import os
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient

from agent_with_whatsapp.conversation import PostgresStore
from agent_with_whatsapp.shop import MemoryShop, PostgresShop, create_router
from agent_with_whatsapp.shop.seed import DEMO_INGREDIENTS, DEMO_PRODUCTS, DEMO_RECIPES
from test_shop import order

PG = os.environ.get("TEST_DATABASE_URL", "")


@pytest.fixture(params=["memory", *(["postgres"] if PG else [])])
def client(request):
    async def lifespan(app):
        if request.param == "memory":
            app.state.shop = MemoryShop()
            yield
            return
        store = await PostgresStore.connect(PG)
        await store.pool.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        await PostgresShop.create(store.pool)
        app.state.shop = await PostgresShop.create(store.pool)  # el segundo arranque no repite los datos de ejemplo
        yield
        await store.close()

    app = FastAPI(lifespan=asynccontextmanager(lifespan))

    def key(x_api_key: str = Header(default="")) -> None:
        if x_api_key != "k":
            raise HTTPException(401)

    app.include_router(create_router("Demo", key))
    with TestClient(app, headers={"X-API-Key": "k"}) as c:
        yield c


def stock(client):
    return {i["name"]: i["stock"] for i in client.get("/api/admin/ingredients").json()["items"]}


def by_name(client, name):
    return next(i for i in client.get("/api/admin/ingredients").json()["items"] if i["name"] == name)


def test_seed_is_consistent(client):
    assert set(DEMO_RECIPES) == {p.name for p in DEMO_PRODUCTS}
    page = client.get("/api/admin/ingredients").json()
    assert len(page["items"]) == len(DEMO_INGREDIENTS) and page["without_recipe"] == []
    assert len(client.get("/api/admin/products/1/recipe").json()) == 5


def test_purchase_waste_and_count(client):
    new = {"name": "Panela", "category": "Despensa", "unit": "kg", "min_stock": 2, "stock": 0.5}
    item = client.post("/api/admin/ingredients", json=new).json()
    url = f"/api/admin/ingredients/{item['id']}"
    assert client.post("/api/admin/ingredients", json={**new, "name": "PANELA"}).status_code == 409

    def move(**body):
        return client.post(f"{url}/movements", json=body)

    r = move(kind="compra", quantity=2.5, total_cost=20000, note="Plaza").json()
    assert (r["stock"], r["cost"]) == (3, 8000)
    assert move(kind="merma", quantity=0.125).json()["stock"] == 2.875
    assert move(kind="conteo", quantity=0).json()["stock"] == 0
    history = client.get(f"{url}/movements").json()
    assert [(m["kind"], m["quantity"]) for m in history] == [
        ("conteo", -2.875), ("merma", -0.125), ("compra", 2.5), ("conteo", 0.5),
    ]
    for bad in ({"kind": "compra", "quantity": 0}, {"kind": "merma", "quantity": -1}, {"kind": "consumo", "quantity": 1},
                {"kind": "merma", "quantity": 1, "total_cost": 5}, {"kind": "compra", "quantity": 0.0001}):
        assert move(**bad).status_code == 422
    assert client.patch(url, json={"min_stock": 5}).json()["name"] == "Panela"
    assert client.patch(url, json={"name": "arroz"}).status_code == 409
    assert client.patch(url, json={"unit": "g"}).status_code == 422
    assert client.delete(url).status_code == 204
    assert client.delete(url).status_code == client.patch(url, json={}).status_code == 404
    assert move(kind="merma", quantity=1).status_code == 404


def test_order_uses_stock_once(client):
    def status(s):
        assert client.patch(f"/api/admin/orders/{oid}", json={"status": s}).status_code == 200

    number = client.post("/api/orders", json=order()).json()
    oid = number["id"]
    bread = by_name(client, "Pan de hamburguesa")
    client.post(f"/api/admin/ingredients/{bread['id']}/movements", json={"kind": "compra", "quantity": 10})
    assert stock(client)["Pan de hamburguesa"] == 10  # un pedido nuevo todavía no gasta nada
    for s in ("preparando", "listo", "entregado", "cancelado", "preparando"):
        status(s)
        now = stock(client)
        # 2 hamburguesas y 1 limonada; sin existencias queda en negativo
        assert (now["Pan de hamburguesa"], now["Carne de res molida"], now["Limón"]) == (8, -300, -80)
    # Volver a "nuevo" devuelve lo descontado aunque la receta haya cambiado
    client.put("/api/admin/products/1/recipe", json={"items": [{"ingredient_id": bread["id"], "quantity": 3}]})
    status("nuevo")
    assert (stock(client)["Pan de hamburguesa"], stock(client)["Carne de res molida"]) == (10, 0)
    status("listo")
    assert (stock(client)["Pan de hamburguesa"], stock(client)["Carne de res molida"]) == (4, 0)
    status("nuevo")
    assert stock(client)["Pan de hamburguesa"] == 10
    last = client.get(f"/api/admin/ingredients/{bread['id']}/movements?limit=1").json()[0]
    assert (last["kind"], last["order_number"]) == ("devolucion", number["number"])


def test_cancelling_before_cooking_uses_nothing(client):
    oid = client.post("/api/orders", json=order()).json()["id"]
    client.patch(f"/api/admin/orders/{oid}", json={"status": "cancelado"})
    assert set(stock(client).values()) == {0}


def test_recipes(client):
    url = "/api/admin/products/7/recipe"
    line = {"ingredient_id": 1, "quantity": 0.5}
    assert client.put(url, json={"items": [line]}).status_code == 204
    assert client.get(url).json() == [line]
    assert client.put(url, json={"items": [line, line]}).status_code == 422
    assert client.put(url, json={"items": [{**line, "quantity": 0}]}).status_code == 422
    assert client.put(url, json={"items": [{**line, "ingredient_id": 9999}]}).status_code == 409
    assert client.get(url).json() == [line]  # un error no borra la receta anterior
    assert client.put("/api/admin/products/999/recipe", json={"items": []}).status_code == 404
    client.delete("/api/admin/ingredients/1")
    assert client.get(url).json() == []
    assert client.get("/api/admin/ingredients").json()["without_recipe"] == ["Limonada"]


def test_low_stock_count(client):
    def low():
        return client.get("/api/admin/summary?since=2020-01-01T00:00:00Z").json()["low_stock"]

    before = low()
    rice = by_name(client, "Arroz")
    client.post(f"/api/admin/ingredients/{rice['id']}/movements", json={"kind": "compra", "quantity": rice["min_stock"]})
    assert low() == before  # justo en el mínimo sigue contando
    client.post(f"/api/admin/ingredients/{rice['id']}/movements", json={"kind": "compra", "quantity": 1})
    assert low() == before - 1
