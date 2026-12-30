import type { CaseKind, Conversation, ConversationState, Customer, Ingredient, OrderStatus, OrderTracking, PaymentState, Unit } from "./types";

const pesos = new Intl.NumberFormat("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 });
const dateTime = new Intl.DateTimeFormat("es-CO", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

const pesosExact = new Intl.NumberFormat("es-CO", { style: "currency", currency: "COP", minimumFractionDigits: 0, maximumFractionDigits: 2 });
const amount = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 3 });

export const money = (value: number, decimals: 0 | 2 = 0) => (decimals ? pesosExact : pesos).format(value);
export const quantity = (value: number, unit: Unit) => `${amount.format(value)} ${unit === "unidad" ? (Math.abs(value) === 1 ? "unidad" : "unidades") : unit}`;

/** Misma regla que el servidor: en el mínimo ya hay que comprar. */
export const stockLevel = (item: Ingredient) => (item.stock <= 0 ? "out" : item.stock <= item.min_stock ? "low" : "ok");
export const when = (iso: string) => dateTime.format(new Date(iso));

/** El servidor guarda los teléfonos con código de país, como lo pide wa.me. */
export const whatsapp = (phone: string) => `https://wa.me/${phone}`;
export const customerName = (customer: Customer) => customer.name || customer.whatsapp_name || customer.phone;

export const STATUS_LABEL: Record<OrderStatus, string> = {
  por_pagar: "Por pagar",
  nuevo: "Nuevo",
  preparando: "Preparando",
  listo: "Listo",
  en_camino: "En camino",
  entregado: "Entregado",
  cancelado: "Cancelado",
};
export const PAYMENT_LABEL: Record<PaymentState, string> = {
  "": "",
  pendiente: "Esperando comprobante",
  en_revision: "Comprobante por revisar",
  rechazado: "No coincide",
  validado: "Validado",
};
/** Sin pagar: solo se puede cancelar o validar el pago. */
export const unpaid = (order: Pick<OrderTracking, "payment">) => order.payment !== "" && order.payment !== "validado";
/** Misma regla que el servidor (Order.customer_can_change). */
export const customerCanChange = (order: OrderTracking) =>
  order.status === "nuevo" ? order.payment !== "validado" : order.status === "por_pagar" && order.payment !== "en_revision";
export const STATUSES = Object.keys(STATUS_LABEL) as OrderStatus[];

/** Recorrido normal de un pedido: para recoger no pasa por "en camino". */
export function steps(order: Pick<OrderTracking, "delivery" | "payment">): OrderStatus[] {
  const path: OrderStatus[] = order.delivery === "domicilio"
    ? ["nuevo", "preparando", "listo", "en_camino", "entregado"]
    : ["nuevo", "preparando", "listo", "entregado"];
  return order.payment ? ["por_pagar", ...path] : path;
}

const ACTION: Partial<Record<OrderStatus, string>> = {
  preparando: "Preparar",
  listo: "Marcar listo",
  en_camino: "Enviar",
  entregado: "Entregar",
};

export function nextStep(order: OrderTracking): { status: OrderStatus; label: string } | null {
  if (order.status === "por_pagar") return null; // entra al validar el pago
  const path = steps(order);
  const index = path.indexOf(order.status);
  const status = index >= 0 ? path[index + 1] : undefined;
  return status ? { status, label: ACTION[status]! } : null;
}

// ---------------- Conversaciones ----------------
export const CASE_LABEL: Record<CaseKind, string> = {
  cancelacion: "Cancelación",
  cambio: "Cambio",
  reclamo: "Queja o reclamo",
  humano: "Pide una persona",
};
export const STATE_LABEL: Record<ConversationState, string> = {
  attention: "Requiere atención",
  in_progress: "En atención",
  taken: "Lo lleva el equipo",
  saturated: "Saturando",
  normal: "Con el bot",
};
export const PAUSE_LABEL = { flood: "Demasiados mensajes seguidos", off_topic: "Insiste en temas ajenos al restaurante" };
export const times = (n: number) => `${n} ${n === 1 ? "vez" : "veces"}`;
export const CHANNEL_LABEL = { web: "Chat web", telegram: "Telegram", whatsapp: "WhatsApp" };
export const contactName = (c: Conversation) => c.name || c.phone || (c.web ? "Cliente de la web" : `Cliente de ${CHANNEL_LABEL[c.channel]}`);

const ATTACHMENT: Record<string, string> = {
  audioMessage: "Audio", imageMessage: "Foto", videoMessage: "Video", stickerMessage: "Sticker", documentMessage: "Documento",
  locationMessage: "Ubicación", contactMessage: "Contacto",
};
/** Los adjuntos sin texto se guardan como [audioMessage]. */
export const readable = (text: string, hint = "") => text.replace(/^\[(\w+)\]$/gm, (all, type) => (ATTACHMENT[type] ? `[${ATTACHMENT[type]}${hint}]` : all));

export function waiting(iso: string): string {
  const minutes = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 60_000));
  if (minutes < 1) return "un momento";
  if (minutes < 60) return `${minutes} min`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)} h`;
  const days = Math.floor(minutes / 1440);
  return `${days} ${days === 1 ? "día" : "días"}`;
}
