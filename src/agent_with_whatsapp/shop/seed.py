"""Carta de ejemplo: se carga una sola vez, al crear la tabla de productos."""

from .models import ProductIn


def _p(name: str, price: int, category: str, image: str, description: str) -> ProductIn:
    return ProductIn(
        name=name, price=price, category=category, description=description, image_url=f"/static/menu/{image}.svg"
    )


DEMO_PRODUCTS = [
    _p("Hamburguesa clásica", 24000, "Platos fuertes", "hamburguesa", "Carne de res, queso, tomate y lechuga."),
    _p("Pizza de pepperoni", 32000, "Platos fuertes", "pizza", "Salsa de tomate, mozzarella y pepperoni."),
    _p("Tacos de pollo", 22000, "Platos fuertes", "tacos", "Tres tacos con pollo, lechuga y pico de gallo."),
    _p("Perro caliente", 16000, "Platos fuertes", "perro", "Salchicha a la plancha con mostaza."),
    _p("Papas fritas", 9000, "Entradas", "papas", "Porción de papas a la francesa."),
    _p("Ensalada fresca", 18000, "Entradas", "ensalada", "Hojas verdes, tomate, huevo y aguacate."),
    _p("Limonada", 7000, "Bebidas", "limonada", "Limón recién exprimido y hielo."),
    _p("Brownie con helado", 13000, "Postres", "brownie", "Brownie de chocolate con helado de vainilla."),
]


def _i(name: str, category: str, unit: str, min_stock: int) -> dict[str, object]:
    return {"name": name, "category": category, "unit": unit, "min_stock": min_stock}


# Insumos típicos de un restaurante, para no empezar de cero. Existencias y costos en 0: son datos reales del local.
# Se cargan una sola vez, al crear la tabla de insumos. Los mínimos son una sugerencia.
DEMO_INGREDIENTS = [
    _i("Carne de res molida", "Carnes", "g", 3000),
    _i("Pechuga de pollo", "Carnes", "g", 3000),
    _i("Salchicha", "Carnes", "unidad", 20),
    _i("Pepperoni", "Carnes", "g", 500),
    _i("Queso tajado", "Lácteos y huevos", "unidad", 30),
    _i("Queso mozzarella", "Lácteos y huevos", "g", 2000),
    _i("Huevos", "Lácteos y huevos", "unidad", 30),
    _i("Mantequilla", "Lácteos y huevos", "g", 500),
    _i("Helado de vainilla", "Lácteos y huevos", "g", 1000),
    _i("Tomate", "Frutas y verduras", "g", 2000),
    _i("Lechuga", "Frutas y verduras", "g", 1000),
    _i("Cebolla", "Frutas y verduras", "g", 2000),
    _i("Cilantro", "Frutas y verduras", "g", 200),
    _i("Aguacate", "Frutas y verduras", "g", 1000),
    _i("Papa", "Frutas y verduras", "g", 5000),
    _i("Limón", "Frutas y verduras", "g", 2000),
    _i("Pan de hamburguesa", "Panadería", "unidad", 20),
    _i("Pan de perro", "Panadería", "unidad", 20),
    _i("Tortilla de maíz", "Panadería", "unidad", 40),
    _i("Harina de trigo", "Despensa", "g", 5000),
    _i("Levadura", "Despensa", "g", 100),
    _i("Arroz", "Despensa", "g", 5000),
    _i("Salsa de tomate", "Despensa", "g", 1000),
    _i("Mostaza", "Despensa", "g", 500),
    _i("Aceite", "Despensa", "ml", 3000),
    _i("Sal", "Despensa", "g", 1000),
    _i("Azúcar", "Despensa", "g", 2000),
    _i("Chocolate", "Despensa", "g", 500),
    _i("Hielo", "Bebidas", "g", 3000),
    _i("Caja para llevar", "Empaques", "unidad", 50),
    _i("Vaso desechable", "Empaques", "unidad", 50),
    _i("Servilletas", "Empaques", "unidad", 200),
]

# Cantidades aproximadas por porción, para los productos de ejemplo
DEMO_RECIPES: dict[str, dict[str, int]] = {
    "Hamburguesa clásica": {
        "Pan de hamburguesa": 1, "Carne de res molida": 150, "Queso tajado": 1, "Tomate": 40, "Lechuga": 20,
    },
    "Pizza de pepperoni": {
        "Harina de trigo": 200, "Levadura": 3, "Salsa de tomate": 80, "Queso mozzarella": 150, "Pepperoni": 60,
        "Aceite": 10, "Sal": 4,
    },
    "Tacos de pollo": {
        "Tortilla de maíz": 3, "Pechuga de pollo": 150, "Lechuga": 30, "Tomate": 50, "Cebolla": 20, "Cilantro": 5,
    },
    "Perro caliente": {"Pan de perro": 1, "Salchicha": 1, "Mostaza": 15},
    "Papas fritas": {"Papa": 250, "Aceite": 30, "Sal": 3},
    "Ensalada fresca": {"Lechuga": 100, "Tomate": 80, "Huevos": 1, "Aguacate": 80},
    "Limonada": {"Limón": 80, "Azúcar": 30, "Hielo": 100},
    "Brownie con helado": {
        "Chocolate": 50, "Mantequilla": 30, "Harina de trigo": 30, "Azúcar": 40, "Huevos": 1, "Helado de vainilla": 80,
    },
}
