import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ChevronRight } from "lucide-react";
import { Link } from "react-router";
import { api, useStoreName } from "../api";
import { ErrorText } from "../components/ui";
import { money, steps, when } from "../format";
import type { OrderTracking } from "../types";
import { STEP, finished } from "./TrackingPage";

/** Pedidos hechos en este navegador, del más reciente al más antiguo. Se actualiza mientras haya alguno en curso. */
export const useMyOrders = () =>
  useQuery({
    queryKey: ["my-orders"],
    queryFn: () => api<OrderTracking[]>("/orders"),
    refetchInterval: (query) => (query.state.data?.some((o) => !finished(o.status)) ? 15_000 : false),
  });

function OrderCard({ order }: { order: OrderTracking }) {
  const path = steps(order);
  const current = path.indexOf(order.status);
  return (
    <li>
      <Link className="my-order" to={`/pedido/${order.id}`}>
        <span className="my-order-head">
          <strong>Pedido #{order.number}</strong>
          <span className={`badge ${order.status}`}>{STEP[order.status]}</span>
        </span>
        {!finished(order.status) && (
          <span className="progress" aria-hidden="true">
            {path.map((step, i) => <span key={step} className={i <= current ? "on" : ""} />)}
          </span>
        )}
        <span>{order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</span>
        <span className="my-order-foot">
          <span className="muted">{when(order.created_at)} · {order.delivery === "domicilio" ? "A domicilio" : "Recoges en el local"}</span>
          <strong>{money(order.total)}</strong>
          <ChevronRight size={18} aria-hidden="true" />
        </span>
      </Link>
    </li>
  );
}

export function MyOrdersPage() {
  const name = useStoreName();
  const { data: orders, error, isPending } = useMyOrders();
  const pending = orders?.filter((o) => !finished(o.status)) ?? [];
  const past = orders?.filter((o) => finished(o.status)) ?? [];

  return (
    <div className="store">
      <title>{name ? `Mis pedidos · ${name}` : "Mis pedidos"}</title>
      <header className="store-head"><h1>{name}</h1></header>
      <main className="tracking">
        <Link className="back" to="/"><ArrowLeft size={18} /> Volver a la carta</Link>
        <h2>Mis pedidos</h2>
        <ErrorText error={error} />
        {isPending && <p className="muted" role="status">Cargando tus pedidos…</p>}
        {orders && (
          <>
            <h3 className="my-orders-title">En curso {pending.length > 0 && <span className="count">{pending.length}</span>}</h3>
            {pending.length ? (
              <ul className="my-orders" aria-live="polite">{pending.map((o) => <OrderCard key={o.id} order={o} />)}</ul>
            ) : (
              <p className="muted">No tienes pedidos en curso.</p>
            )}
            {past.length > 0 && (
              <>
                <h3 className="my-orders-title">Anteriores</h3>
                <ul className="my-orders">{past.map((o) => <OrderCard key={o.id} order={o} />)}</ul>
              </>
            )}
            <p className="muted my-orders-note">Aquí ves los pedidos hechos desde este navegador. Si pediste por Telegram o WhatsApp, pregúntanos por ese chat.</p>
          </>
        )}
      </main>
    </div>
  );
}
