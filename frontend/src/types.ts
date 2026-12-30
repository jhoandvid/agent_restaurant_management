export type OrderStatus = "nuevo" | "preparando" | "listo" | "en_camino" | "entregado" | "cancelado";
export type Delivery = "domicilio" | "recoger";

export interface Product {
  id: number;
  name: string;
  description: string;
  price: number;
  category: string;
  image_url: string | null;
  available: boolean;
}

export interface OrderTracking {
  id: string;
  number: number;
  status: OrderStatus;
  delivery: Delivery;
  items: { product_id: number; name: string; price: number; quantity: number }[];
  total: number;
  created_at: string;
}

/** Datos que este navegador recuerda del cliente. */
export interface Profile {
  name: string;
  phone: string;
  address: string;
}

export interface ChatHistory {
  messages: { role: "user" | "assistant"; text: string }[];
  profile: Profile;
}

export interface ChatReply {
  text: string;
  products: Product[];
  options: string[];
  cart: Record<number, number>;
  order: OrderTracking | null;
  profile: Profile;
  menu_pdf: string | null;
}

export interface Order extends OrderTracking {
  customer_name: string;
  phone: string;
  address: string;
  notes: string;
}

export interface OrderPage {
  items: Order[];
  total: number;
  counts: Partial<Record<OrderStatus, number>>;
}

/** Se identifica por el teléfono. Los totales no cuentan pedidos cancelados. */
export interface Customer {
  phone: string;
  name: string;
  address: string;
  whatsapp_name: string;
  created_at: string;
  last_message_at: string | null;
  orders: number;
  spent: number;
  last_order_at: string | null;
}

export interface CustomerPage {
  items: Customer[];
  total: number;
}

export interface Summary {
  active: number;
  orders: number;
  sales: number;
  low_stock: number;
}

export type Unit = "g" | "kg" | "ml" | "l" | "unidad";

export interface Ingredient {
  id: number;
  name: string;
  category: string;
  unit: Unit;
  stock: number;
  min_stock: number;
  cost: number;
}

export interface InventoryPage {
  items: Ingredient[];
  without_recipe: string[];
}

export interface Movement {
  id: number;
  kind: "compra" | "merma" | "conteo" | "consumo" | "devolucion";
  quantity: number;
  stock_after: number;
  note: string;
  order_number: number | null;
  created_at: string;
}

export interface RecipeItem {
  ingredient_id: number;
  quantity: number;
}
