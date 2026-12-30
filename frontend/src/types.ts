export type OrderStatus = "por_pagar" | "nuevo" | "preparando" | "listo" | "en_camino" | "entregado" | "cancelado";
export type Delivery = "domicilio" | "recoger";

export type PaymentState = "" | "pendiente" | "en_revision" | "rechazado" | "validado";

export interface Account {
  method: string;
  number: string;
  holder: string;
}

export interface PaymentSettings {
  enabled: boolean;
  accounts: Account[];
  instructions: string;
  reader: "" | "api" | "personal";
  reads_own_chat: boolean;
}

export interface OrderPaymentInfo {
  state: PaymentState;
  note: string;
  accounts: Account[];
  instructions: string;
}

export interface Receipt {
  id: number;
  mime: string;
  reading: { amount: number; recipient_name: string; recipient_account: string; reference: string; date: string } | null;
  issues: string[];
  created_at: string;
}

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
  payment: PaymentState;
}

/** Datos que este navegador recuerda del cliente. */
export interface Profile {
  name: string;
  phone: string;
  address: string;
}

export type Role = "user" | "assistant" | "human";

export interface ChatHistory {
  messages: { role: Role; text: string; at?: string | null }[];
  profile: Profile;
  attended: boolean;
  paused: boolean;
  /** Pedido que espera el comprobante: muestra el botón para enviarlo. */
  receipt_for: { order_id: string; number: number } | null;
  /** Solo si el bot lo cambió al retomar el chat. */
  cart?: Record<number, number> | null;
}

export interface ChatReply {
  text: string;
  products: Product[];
  options: string[];
  cart: Record<number, number>;
  order: OrderTracking | null;
  profile: Profile;
  menu_pdf: string | null;
  attended: boolean;
  paused: boolean;
  /** Pedido que espera el comprobante: muestra el botón para enviarlo. */
  receipt_for: { order_id: string; number: number } | null;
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
  attention: number;
  payments: number;
}

export type CaseKind = "cancelacion" | "cambio" | "reclamo" | "humano";
/** attention = rojo; in_progress = el equipo ya contestó; taken = lo lleva el equipo sin caso; saturated = bot en pausa; normal = el bot. */
export type ConversationState = "attention" | "in_progress" | "taken" | "saturated" | "normal";

export interface Conversation {
  instance: string;
  chat_id: string;
  web: boolean;
  channel: "web" | "telegram" | "whatsapp";
  name: string;
  phone: string;
  last_role: Role | null;
  last_text: string;
  last_at: string | null;
  state: ConversationState;
  waiting_since: string | null;
  case: { kind: CaseKind; reason: string; order_number: number | null; created_at: string } | null;
  /** Hay caso, pero nadie respondió a tiempo y el bot sigue conversando. */
  bot_back: boolean;
  /** Última pausa por saturación en 24 h; puede haber terminado. */
  pause: { level: number; reason: "flood" | "off_topic"; until: string } | null;
}

export interface ConversationPage {
  items: Conversation[];
  total: number;
  counts: Partial<Record<ConversationState, number>>;
}

export interface ConversationDetail {
  conversation: Conversation;
  messages: { role: Role; text: string; at: string | null; file: string | null }[];
  customer: Customer | null;
  orders: Order[];
  reachable: boolean;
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

export interface BotSettings {
  enabled: boolean;
  off_since: string | null;
}

export interface TelegramStatus {
  state: "off" | "connecting" | "open" | "error";
  username: string;
  problem: string;
}

export type EvalChannel = "telegram" | "whatsapp" | "web";

export interface EvalResult {
  scenario: string;
  name: string;
  about: string;
  status: "waiting" | "talking" | "judging" | "done" | "error" | "stopped";
  /** system: lo que pasó y no es un mensaje (botones, pedido creado, traspaso). */
  lines: { role: "user" | "assistant" | "system"; text: string }[];
  verdict: {
    summary: string;
    scores: { id: string; label: string; score: number; reason: string }[];
    problems: { quote: string; issue: string; suggestion: string }[];
    average: number;
    passed: boolean;
  } | null;
  error: string;
}

export interface EvalRun {
  id: string;
  channel: EvalChannel;
  agent: string;
  created_at: string;
  status: "running" | "done" | "stopped";
  results: EvalResult[];
}

export interface Evals {
  /** Por qué no se puede evaluar; vacío si se puede. */
  problem: string;
  running: string | null;
  channels: { id: EvalChannel; agent: string }[];
  scenarios: { id: string; name: string; about: string }[];
  runs: (Pick<EvalRun, "id" | "channel" | "agent" | "created_at" | "status"> & { passed: number; judged: number; total: number; average: number | null })[];
}
