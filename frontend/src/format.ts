import type { Customer, Ingredient, OrderStatus, OrderTracking, Unit } from "./types";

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
  nuevo: "Nuevo",
  preparando: "Preparando",
  listo: "Listo",
  en_camino: "En camino",
  entregado: "Entregado",
  cancelado: "Cancelado",
};
export const STATUSES = Object.keys(STATUS_LABEL) as OrderStatus[];

/** Recorrido normal de un pedido: para recoger no pasa por "en camino". */
export function steps(order: Pick<OrderTracking, "delivery">): OrderStatus[] {
  return order.delivery === "domicilio"
    ? ["nuevo", "preparando", "listo", "en_camino", "entregado"]
    : ["nuevo", "preparando", "listo", "entregado"];
}

const ACTION: Partial<Record<OrderStatus, string>> = {
  preparando: "Preparar",
  listo: "Marcar listo",
  en_camino: "Enviar",
  entregado: "Entregar",
};

export function nextStep(order: OrderTracking): { status: OrderStatus; label: string } | null {
  const path = steps(order);
  const index = path.indexOf(order.status);
  const status = index >= 0 ? path[index + 1] : undefined;
  return status ? { status, label: ACTION[status]! } : null;
}
