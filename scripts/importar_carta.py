"""Carga carta/carta.json en la app que está corriendo, con la API del panel.

    uv run python scripts/importar_carta.py [--ocultar-ejemplo] [--url http://localhost:7400]

Solo crea los productos que falten (por nombre): no toca los que ya existen, así que no pisa cambios del panel.
"""

import argparse
import json
from pathlib import Path

import httpx

from agent_with_whatsapp.config import get_settings
from agent_with_whatsapp.shop.models import ProductIn
from agent_with_whatsapp.shop.seed import DEMO_PRODUCTS

CARTA = Path(__file__).parent.parent / "carta" / "carta.json"


def main() -> None:
    p = argparse.ArgumentParser(description="Carga carta/carta.json en la app")
    p.add_argument("--url", default="http://localhost:7400")
    p.add_argument("--ocultar-ejemplo", action="store_true", help="marca como agotados los productos de ejemplo")
    args = p.parse_args()
    carta = [ProductIn(**item) for item in json.loads(CARTA.read_text("utf-8"))]

    with httpx.Client(base_url=args.url, headers={"X-API-Key": get_settings().app_api_key}, timeout=15) as api:
        # Antes de crear nada: si la app no se reconstruyó, las fotos nuevas no existen todavía
        for product in carta:
            if api.head(product.image_url or "").status_code != 200:
                raise SystemExit(f"Falta la foto {product.image_url}. Ejecuta antes: make restart-app")
        r = api.get("/api/admin/products")
        r.raise_for_status()
        existing = r.json()
        names = {e["name"].lower() for e in existing}
        new = [product for product in carta if product.name.lower() not in names]
        for product in new:
            api.post("/api/admin/products", json=product.model_dump()).raise_for_status()
        print(f"Creados: {len(new)}. Ya existían: {len(carta) - len(new)}.")

        if args.ocultar_ejemplo:
            demo = {(d.name, d.image_url) for d in DEMO_PRODUCTS}
            hide = [e for e in existing if e["available"] and (e["name"], e["image_url"]) in demo]
            for e in hide:
                api.patch(f"/api/admin/products/{e['id']}", json={"available": False}).raise_for_status()
            print(f"Productos de ejemplo ocultos: {len(hide)}. Puedes reactivarlos en /panel/productos.")


if __name__ == "__main__":
    main()
