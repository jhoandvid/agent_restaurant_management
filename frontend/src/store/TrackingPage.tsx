import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Check } from "lucide-react";
import { Link, useParams } from "react-router";
import { ApiError, api, useStoreName } from "../api";
import { ErrorText } from "../components/ui";
import { money, steps, when } from "../format";
import { useMyOrders } from "./MyOrdersPage";
import { OrderActions } from "./OrderActions";
import { OrderPayment } from "./OrderPayment";
import type { OrderStatus, OrderTracking } from "../types";

/** Estados como los lee el cliente. */
export const STEP: Record<OrderStatus, string> = {
  por_pagar: "Esperando el pago",
  nuevo: "Pedido recibido",
  preparando: "En preparación",
  listo: "Listo",
  en_camino: "En camino",
  entregado: "Entregado",
  cancelado: "Cancelado",
};
export const finished = (status?: OrderStatus) => status === "entregado" || status === "cancelado";

export function TrackingPage() {
  const { id = "" } = useParams();
  const name = useStoreName();
  const { data: order, error } = useQuery({
    queryKey: ["order", id],
    queryFn: () => api<OrderTracking>(`/orders/${encodeURIComponent(id)}`),
    refetchInterval: (query) => (finished(query.state.data?.status) ? false : 15_000),
  });
  const mine = useMyOrders().data?.some((o) => o.id === id); // con solo el enlace se ve, no se cambia
  const missing = error instanceof ApiError && error.status === 404;
  const path = order ? steps(order) : [];
  const current = order ? path.indexOf(order.status) : -1;

  return (
    <div className="store">
      <title>{order ? `Pedido #${order.number} · ${name}` : name}</title>
      <header className="store-head"><h1>{name}</h1></header>
      <main className="tracking">
        <Link className="back" to="/pedidos"><ArrowLeft size={18} /> Mis pedidos</Link>
        {missing ? <p>No encontramos este pedido. Revisa que el enlace esté completo.</p> : <ErrorText error={error} />}
        {order && (
          <>
            <h2>Pedido #{order.number}</h2>
            <p className="muted">{when(order.created_at)} · {order.delivery === "domicilio" ? "A domicilio" : "Recoges en el local"}</p>
            <div aria-live="polite">
              {order.status === "cancelado" ? (
                <p className="cancelled">Este pedido fue cancelado. Si no lo esperabas, escríbenos por WhatsApp.</p>
              ) : (
                <ol className="timeline">
                  {path.map((step, i) => (
                    <li key={step} className={i < current || finished(order.status) ? "done" : i === current ? "current" : ""} aria-current={i === current ? "step" : undefined}>
                      <span className="dot">{(i < current || finished(order.status)) && <Check size={16} />}</span>
                      {step === "por_pagar" && order.payment === "validado" ? "Pago confirmado" : STEP[step]}
                    </li>
                  ))}
                </ol>
              )}
            </div>
            {mine && order.payment && order.status !== "cancelado" && !finished(order.status) && <OrderPayment order={order} />}
            <ul className="lines">
              {order.items.map((item) => (
                <li key={`${item.product_id}-${item.price}`}><span>{item.quantity} × {item.name}</span><span>{money(item.price * item.quantity)}</span></li>
              ))}
            </ul>
            <p className="total"><span>Total</span><strong>{money(order.total)}</strong></p>
            {mine && <OrderActions order={order} />}
          </>
        )}
      </main>
    </div>
  );
}
