import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { admin } from "../api";
import { ErrorText, Pager, StatusBadge } from "../components/ui";
import { PAYMENT_LABEL, STATUSES, STATUS_LABEL, money, nextStep, when } from "../format";
import type { Order, OrderPage, OrderStatus } from "../types";
import { PageTitle, useSummary } from "./AdminLayout";
import { OrderDrawer } from "./OrderDrawer";

const PAGE_SIZE = 25;
const RANGES = { "": "Todas las fechas", "1": "Hoy", "7": "Últimos 7 días", "30": "Últimos 30 días" };

function since(days: number): string {
  const date = new Date();
  date.setHours(0, 0, 0, 0);
  date.setDate(date.getDate() - (days - 1));
  return date.toISOString();
}

function useFilters() {
  const [params, setParams] = useSearchParams();
  const rawStatus = params.get("estado") as OrderStatus | null;
  const rawRange = params.get("dias") ?? "";
  const set = (changes: Record<string, string>) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (!("pagina" in changes)) next.delete("pagina"); // otro filtro: de vuelta a la primera
      for (const [name, value] of Object.entries(changes)) value ? next.set(name, value) : next.delete(name);
      return next;
    }, { replace: true });
  return {
    status: rawStatus && STATUSES.includes(rawStatus) ? rawStatus : null,
    q: params.get("q") ?? "",
    range: rawRange in RANGES ? rawRange : "",
    page: Math.max(1, Math.floor(Number(params.get("pagina"))) || 1),
    set,
  };
}

export function OrdersPage() {
  const { status, q, range, page, set } = useFilters();
  const [text, setText] = useState(q);
  const [selected, setSelected] = useState<Order | null>(null);
  const queryClient = useQueryClient();
  const summary = useSummary();

  // Espera a que se deje de escribir antes de buscar
  useEffect(() => {
    if (text === q) return;
    const timer = setTimeout(() => set({ q: text }), 300);
    return () => clearTimeout(timer);
  });

  const { data, error, isPending } = useQuery({
    queryKey: ["admin", "orders", { status, q, range, page }],
    queryFn: () => {
      const params = new URLSearchParams({ q, limit: String(PAGE_SIZE), offset: String((page - 1) * PAGE_SIZE) });
      if (status) params.set("status", status);
      if (range) params.set("since", since(Number(range)));
      return admin<OrderPage>(`/orders?${params}`);
    },
    refetchInterval: 10_000,
    placeholderData: keepPreviousData,
  });

  const update = useMutation({
    mutationFn: ({ order, status }: { order: Order; status: OrderStatus }) =>
      admin<Order>(`/orders/${order.id}`, { method: "PATCH", json: { status } }),
    onSuccess: (order) => {
      setSelected((current) => (current?.id === order.id ? order : current));
      return queryClient.invalidateQueries({ queryKey: ["admin"] });
    },
  });

  const orders = data?.items ?? [];
  const total = data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const everything = Object.values(data?.counts ?? {}).reduce((sum, n) => sum + n, 0);
  const filtered = Boolean(q || status || range);
  const open = selected && (orders.find((o) => o.id === selected.id) ?? selected);

  // Si la página quedó vacía (menos pedidos que antes), ir a la última que existe
  useEffect(() => {
    if (data && page > pages) set({ pagina: String(pages) });
  });

  return (
    <>
      <PageTitle>{summary.data?.active ? `(${summary.data.active}) Pedidos` : "Pedidos"}</PageTitle>
      <h1>Pedidos</h1>
      <dl className="stats">
        <div><dt>Por atender</dt><dd>{summary.data?.active ?? "–"}</dd></div>
        <div><dt>Pedidos de hoy</dt><dd>{summary.data?.orders ?? "–"}</dd></div>
        <div><dt>Ventas de hoy</dt><dd>{summary.data ? money(summary.data.sales) : "–"}</dd></div>
      </dl>

      <div className="toolbar">
        <div className="search">
          <Search size={18} aria-hidden />
          <input type="search" aria-label="Buscar pedidos" placeholder="Nombre, teléfono, dirección o número" maxLength={80} value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        <select aria-label="Fecha" value={range} onChange={(e) => set({ dias: e.target.value })}>
          {Object.entries(RANGES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </div>
      <div className="chips" role="group" aria-label="Estado">
        <button type="button" aria-pressed={!status} onClick={() => set({ estado: "" })}>Todos <span>{everything}</span></button>
        {STATUSES.map((s) => (
          <button key={s} type="button" aria-pressed={status === s} onClick={() => set({ estado: s })}>
            {STATUS_LABEL[s]} <span>{data?.counts[s] ?? 0}</span>
          </button>
        ))}
      </div>

      <ErrorText error={error ?? (open ? null : update.error)} />
      {isPending && <div className="panel-box skeleton table-skeleton" role="status" aria-label="Cargando pedidos" />}
      {data && !orders.length && (
        <div className="panel-box empty-state">
          <p>{filtered ? "Ningún pedido coincide con estos filtros." : "Todavía no hay pedidos. Aparecerán aquí en cuanto entre el primero."}</p>
          {filtered && <button type="button" className="button" onClick={() => { setText(""); set({ q: "", estado: "", dias: "" }); }}>Quitar filtros</button>}
        </div>
      )}
      {orders.length > 0 && (
        <div className="panel-box">
          <table className="orders">
            <thead>
              <tr><th>Pedido</th><th>Cliente</th><th>Productos</th><th>Entrega</th><th className="num">Total</th><th>Estado</th><th><span className="sr-only">Acción</span></th></tr>
            </thead>
            <tbody>
              {orders.map((order) => {
                const next = nextStep(order);
                const busy = update.isPending && update.variables.order.id === order.id;
                return (
                  <tr key={order.id} onClick={() => { update.reset(); setSelected(order); }}>
                    <td className="c-number">
                      <button type="button" className="link" aria-label={`Ver pedido ${order.number}`}>#{order.number}</button>
                      <small className="muted">{when(order.created_at)}</small>
                    </td>
                    <td className="c-customer">{order.customer_name}<small className="muted">{order.phone}</small></td>
                    <td className="c-items">{order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</td>
                    <td className="c-delivery">{order.delivery === "domicilio" ? "Domicilio" : "Recoger"}</td>
                    <td className="c-total num"><strong>{money(order.total)}</strong></td>
                    <td className="c-status"><StatusBadge status={order.status} />{order.status === "por_pagar" && <small className={order.payment === "en_revision" ? "waiting" : "muted"}>{PAYMENT_LABEL[order.payment]}</small>}</td>
                    <td className="c-action">
                      {order.payment === "en_revision" && order.status === "por_pagar" && (
                        <button type="button" className="button small primary" aria-label={`Revisar pago del pedido ${order.number}`} onClick={(event) => { event.stopPropagation(); update.reset(); setSelected(order); }}>Revisar pago</button>
                      )}
                      {next && (
                        <button
                          type="button"
                          className="button small"
                          aria-label={`${next.label} pedido ${order.number}`}
                          disabled={busy}
                          onClick={(event) => { event.stopPropagation(); update.mutate({ order, status: next.status }); }}
                        >
                          {next.label}
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <Pager total={total} page={page} pageSize={PAGE_SIZE} unit={["pedido", "pedidos"]} onPage={(n) => set({ pagina: String(n) })} />
      {open && (
        <OrderDrawer order={open} busy={update.isPending} error={update.error} onStatus={(s) => update.mutate({ order: open, status: s })} onClose={() => setSelected(null)} />
      )}
    </>
  );
}
