import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent_with_whatsapp.app import app
from agent_with_whatsapp.shop import MemoryShop, routes
from agent_with_whatsapp.shop.models import ProductIn
from agent_with_whatsapp.shop.seed import DEMO_INGREDIENTS, DEMO_PRODUCTS

ADMIN = {"X-API-Key": "test-app-api-key-0123456789abc"}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


@pytest.fixture
def client():
    app.state.shop = MemoryShop()
    return TestClient(app)


def order(**changes):
    return {
        "customer_name": "Ana", "phone": "+57 300 111 2233", "delivery": "domicilio", "address": "Calle 1 # 2-3",
        "items": [{"product_id": 1, "quantity": 2}, {"product_id": 7, "quantity": 1}],
        "expected_total": 55000, **changes,
    }


def test_pages_are_served(client, tmp_path, monkeypatch):
    monkeypatch.setattr(routes, "WEB_DIR", tmp_path)
    assert client.get("/").status_code == 503  # sin compilar: aviso claro
    (tmp_path / "index.html").write_text("<div id=root></div>")
    for path in ("/", "/panel", "/panel/productos", "/pedidos", "/pedido/abc"):
        assert client.get(path).status_code == 200
    assert client.get("/api/no-existe").status_code == 404


def test_demo_images_exist():
    public = Path(__file__).parent.parent / "frontend" / "public"
    for product in DEMO_PRODUCTS:
        assert (public / product.image_url.lstrip("/")).is_file()


def test_bakery_menu_is_valid():
    root = Path(__file__).parent.parent
    carta = [ProductIn(**p) for p in json.loads((root / "carta" / "carta.json").read_text("utf-8"))]
    assert len({p.name.lower() for p in carta}) == len(carta) == 50
    for product in carta:
        assert (root / "frontend/public" / product.image_url.lstrip("/")).is_file()
    assert (root / "frontend/public/static/carta.pdf").read_bytes().startswith(b"%PDF")


def test_admin_filters_searches_and_paginates_orders(client):
    ids = [client.post("/api/orders", json=order(customer_name=n)).json()["id"] for n in ("Ana", "Luis", "Mariana")]
    client.patch(f"/api/admin/orders/{ids[1]}", json={"status": "cancelado"}, headers=ADMIN)

    def search(query=""):
        page = client.get(f"/api/admin/orders?{query}", headers=ADMIN).json()
        return [o["customer_name"] for o in page["items"]], page["total"]

    assert search() == (["Mariana", "Luis", "Ana"], 3)
    assert search("limit=1&offset=1") == (["Luis"], 3)
    assert search("status=nuevo&status=listo") == (["Mariana", "Ana"], 2)
    assert search("q=ANA") == (["Mariana", "Ana"], 2)
    assert search("q=%232") == (["Luis"], 1)
    assert search("q=300 111") == (["Mariana", "Luis", "Ana"], 3)
    assert search("q=%25") == ([], 0)
    assert search("since=2999-01-01T00:00:00Z") == ([], 0)
    counts = client.get("/api/admin/orders?status=nuevo", headers=ADMIN).json()["counts"]
    assert counts == {"nuevo": 2, "cancelado": 1}
    summary = client.get("/api/admin/summary?since=2020-01-01T00:00:00Z", headers=ADMIN).json()
    assert summary == {"active": 2, "orders": 2, "sales": 2 * 55000, "low_stock": len(DEMO_INGREDIENTS), "attention": 0, "payments": 0}


def test_order_uses_menu_prices_and_hides_personal_data(client):
    r = client.post("/api/orders", json=order())
    assert r.status_code == 201
    assert r.json()["total"] == 2 * 24000 + 7000
    tracking = client.get(f"/api/orders/{r.json()['id']}").json()
    assert tracking["status"] == "nuevo"
    assert not {"phone", "address", "customer_name"} & tracking.keys()
    assert client.get("/api/admin/orders", headers=ADMIN).json()["items"][0]["phone"] == "573001112233"


@pytest.mark.parametrize("changes", [
    {"items": []}, {"items": [{"product_id": 1, "quantity": 0}]}, {"items": [{"product_id": 1, "quantity": -3}]},
    {"address": "  "}, {"phone": "abc"}, {"customer_name": " "}, {"total": 1},
    {"items": [{"product_id": 1, "quantity": 1, "price": 1}]}, {"expected_total": None}, {"expected_total": -1},
])
def test_invalid_orders_are_rejected(client, changes):
    assert client.post("/api/orders", json=order(**changes)).status_code == 422


def test_tampered_or_outdated_total_is_rejected(client):
    r = client.post("/api/orders", json=order(expected_total=1))
    assert r.status_code == 409 and r.json()["detail"]["total"] == 55000
    client.patch("/api/admin/products/7", json={"price": 8000}, headers=ADMIN)
    assert client.post("/api/orders", json=order()).status_code == 409
    assert client.get("/api/admin/orders", headers=ADMIN).json()["total"] == 0
    assert client.post("/api/orders", json=order(expected_total=56000)).json()["total"] == 56000


def test_unavailable_product_cannot_be_ordered(client):
    assert client.patch("/api/admin/products/1", json={"available": False}, headers=ADMIN).status_code == 200
    assert 1 not in [p["id"] for p in client.get("/api/products").json()]
    r = client.post("/api/orders", json=order())
    assert r.status_code == 409
    assert r.json()["detail"]["product_ids"] == [1]


def test_order_status_changes(client):
    oid = client.post("/api/orders", json=order()).json()["id"]
    url = f"/api/admin/orders/{oid}"
    assert client.patch(url, json={"status": "inventado"}, headers=ADMIN).status_code == 422
    assert client.patch(url, json={"status": "preparando"}, headers=ADMIN).status_code == 200
    assert client.get(f"/api/orders/{oid}").json()["status"] == "preparando"


def test_each_browser_lists_only_its_own_orders(client):
    ids = [client.post("/api/orders", json=order()).json()["id"] for _ in range(2)]
    client.patch(f"/api/admin/orders/{ids[0]}", json={"status": "en_camino"}, headers=ADMIN)
    mine = client.get("/api/orders").json()
    assert [(o["id"], o["status"]) for o in mine] == [(ids[1], "nuevo"), (ids[0], "en_camino")]
    assert not {"phone", "address", "customer_name"} & mine[0].keys()
    # Otro navegador no los ve, ni siquiera después de pedir con el mismo teléfono
    other = TestClient(app)
    assert other.get("/api/orders").json() == []
    third = other.post("/api/orders", json=order()).json()["id"]
    assert [o["id"] for o in other.get("/api/orders").json()] == [third]


def test_product_lifecycle_and_photo(client):
    new = {"name": "Arepa", "price": 5000, "category": "Entradas"}
    pid = client.post("/api/admin/products", json=new, headers=ADMIN).json()["id"]
    url = f"/api/admin/products/{pid}"
    assert client.patch(url, json={"price": 6000}, headers=ADMIN).json()["name"] == "Arepa"
    assert client.put(f"{url}/image", content=b"<svg onload=alert(1)>", headers=ADMIN).status_code == 415
    assert client.put(f"{url}/image", content=PNG + b"0" * 5 * 1024 * 1024, headers=ADMIN).status_code == 413
    image_url = client.put(f"{url}/image", content=PNG, headers=ADMIN).json()["image_url"]
    assert client.get(image_url).content == PNG
    assert client.delete(url, headers=ADMIN).status_code == 204
    assert client.get(image_url).status_code == 404


def test_image_url_must_be_http(client):
    body = {"name": "x", "price": 1, "category": "x", "image_url": "javascript:alert(1)"}
    assert client.post("/api/admin/products", json=body, headers=ADMIN).status_code == 422


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/api/admin/orders"), ("GET", "/api/admin/summary"), ("PATCH", "/api/admin/orders/x"), ("GET", "/api/admin/products"),
    ("POST", "/api/admin/products"), ("PATCH", "/api/admin/products/1"), ("DELETE", "/api/admin/products/1"),
    ("PUT", "/api/admin/products/1/image"), ("GET", "/api/admin/ingredients"), ("POST", "/api/admin/ingredients"),
    ("PATCH", "/api/admin/ingredients/1"), ("DELETE", "/api/admin/ingredients/1"),
    ("GET", "/api/admin/ingredients/1/movements"), ("POST", "/api/admin/ingredients/1/movements"),
    ("GET", "/api/admin/conversations"), ("GET", "/api/admin/conversations/main/x"),
    ("POST", "/api/admin/conversations/main/x/messages"), ("POST", "/api/admin/conversations/main/x/take"),
    ("POST", "/api/admin/conversations/main/x/resolve"),
    ("GET", "/api/admin/products/1/recipe"), ("PUT", "/api/admin/products/1/recipe"),
])
def test_admin_requires_api_key(client, method, path):
    assert client.request(method, path, json={}).status_code == 401
