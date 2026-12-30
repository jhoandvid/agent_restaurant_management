import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { ApiError, api, useStore } from "../api";
import { ErrorText } from "../components/ui";
import { customerCanChange, money } from "../format";
import type { OrderTracking, Product } from "../types";
import { Quantity } from "./StorePage";
import { finished } from "./TrackingPage";

/** Lo que el cliente puede hacer con un pedido suyo: editarlo o cancelarlo si es nuevo; si no, pedir ayuda. */
export function OrderActions({ order }: { order: OrderTracking }) {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const refresh = (updated?: OrderTracking) => {
    if (updated) queryClient.setQueryData(["order", order.id], updated);
    else queryClient.invalidateQueries({ queryKey: ["order", order.id] });
    queryClient.invalidateQueries({ queryKey: ["my-orders"] });
  };
  // Un 409 casi siempre es que la cocina acaba de empezarlo: al recargar aparecen las opciones que siguen
  const onError = (error: Error) => { if (error instanceof ApiError && error.status === 409) refresh(); };
  const cancel = useMutation({ mutationFn: () => api<OrderTracking>(`/orders/${order.id}/cancel`, { method: "POST" }), onSuccess: refresh, onError });
  const edit = useMutation({
    mutationFn: (items: object[]) => api<OrderTracking>(`/orders/${order.id}`, { method: "PATCH", json: { items } }),
    onSuccess: (updated) => { setEditing(false); refresh(updated); },
    onError,
  });

  if (order.status === "cancelado") return null;
  if (!customerCanChange(order)) {
    return <><ErrorText error={cancel.error ?? edit.error} /><Help order={order} /></>;
  }
  if (editing) return <Editor order={order} busy={edit.isPending} error={edit.error} onSave={edit.mutate} onClose={() => { edit.reset(); setEditing(false); }} />;
  return (
    <section className="order-actions">
      <p className="muted">{order.status === "por_pagar" ? "Puedes cambiarlo o cancelarlo antes de pagar." : "Puedes cambiarlo o cancelarlo mientras la cocina no lo empiece."}</p>
      <ErrorText error={cancel.error} />
      <div className="row">
        <button type="button" className="button primary" onClick={() => setEditing(true)}>Editar pedido</button>
        <button type="button" className="button danger" disabled={cancel.isPending} onClick={() => confirm(`¿Cancelar el pedido #${order.number}?`) && cancel.mutate()}>Cancelar pedido</button>
      </div>
    </section>
  );
}

function Editor({ order, busy, error, onSave, onClose }: { order: OrderTracking; busy: boolean; error: Error | null; onSave: (items: object[]) => void; onClose: () => void }) {
  const { data: products = [] } = useQuery({ queryKey: ["products"], queryFn: () => api<Product[]>("/products") });
  const [wanted, setWanted] = useState<Map<number, number>>(() => {
    const start = new Map<number, number>();
    for (const i of order.items) start.set(i.product_id, (start.get(i.product_id) ?? 0) + i.quantity);
    return start;
  });
  const byId = new Map(products.map((p) => [p.id, p]));
  const change = (id: number, delta: number) => setWanted((m) => new Map(m).set(id, Math.max(0, (m.get(id) ?? 0) + delta)));
  // Igual que el servidor: lo ya pedido conserva su precio y lo agregado va al de hoy
  const cost = (id: number, quantity: number) => {
    let left = quantity, sum = 0;
    for (const line of order.items.filter((i) => i.product_id === id)) {
      const kept = Math.min(left, line.quantity);
      sum += kept * line.price;
      left -= kept;
    }
    return sum + left * (byId.get(id)?.price ?? 0);
  };
  const lines = [...wanted];
  const items = lines.filter(([, q]) => q > 0);
  const total = items.reduce((sum, [id, q]) => sum + cost(id, q), 0);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    onSave(items.map(([product_id, quantity]) => ({ product_id, quantity })));
  };
  return (
    <form className="form order-actions" onSubmit={submit}>
      <h3>Editar pedido</h3>
      <ul className="lines">
        {lines.map(([id, quantity]) => {
          const name = order.items.find((i) => i.product_id === id)?.name ?? byId.get(id)?.name ?? "";
          return (
            <li key={id}>
              <div>{name}<small className="muted">{quantity ? money(cost(id, quantity)) : "Se quitará"}</small></div>
              <Quantity product={{ name }} quantity={quantity} onChange={(d) => change(id, d)} />
            </li>
          );
        })}
      </ul>
      <label>
        Agregar otro producto
        <select value="" onChange={(e) => change(Number(e.target.value), 1)}>
          <option value="" disabled>Elige de la carta</option>
          {products.filter((p) => !wanted.get(p.id)).map((p) => <option key={p.id} value={p.id}>{p.name} · {money(p.price)}</option>)}
        </select>
      </label>
      <p className="total"><span>Nuevo total</span><strong>{money(total)}</strong></p>
      {!items.length && <p className="muted">Si ya no quieres nada, cancela el pedido.</p>}
      <ErrorText error={error} />
      <div className="row">
        <button type="submit" className="button primary" disabled={busy || !items.length}>{busy ? "Guardando…" : "Guardar cambios"}</button>
        <button type="button" className="button" disabled={busy} onClick={onClose}>Volver</button>
      </div>
    </form>
  );
}

function Help({ order }: { order: OrderTracking }) {
  const queryClient = useQueryClient();
  const { data: store } = useStore();
  const [open, setOpen] = useState(false);
  const done = finished(order.status);
  const send = useMutation({
    mutationFn: (json: object) => api<void>(`/orders/${order.id}/help`, { method: "POST", json }),
    onSuccess: () => queryClient.removeQueries({ queryKey: ["chat"] }), // el chat debe abrir ya con esta solicitud
  });
  if (send.isSuccess) {
    return (
      <div className="order-actions help-sent" role="status">
        <strong>Ya le avisamos a un encargado.</strong>
        {store?.chat ? <p>Te responde por el chat de esta página. <Link to="/?chat=1">Abrir el chat</Link></p> : <p>Se comunicará contigo al número del pedido.</p>}
      </div>
    );
  }
  if (!open) {
    return (
      <section className="order-actions">
        {!done && <p className="muted">{order.status === "por_pagar" || order.status === "nuevo" ? "Tu pedido ya tiene un pago" : "La cocina ya empezó tu pedido"}: un encargado debe revisar cualquier cambio.</p>}
        <button type="button" className="button" onClick={() => setOpen(true)}>{done ? "Reportar un problema" : "Pedir cambio o cancelación"}</button>
      </section>
    );
  }
  return (
    <form className="form order-actions" onSubmit={(e) => { e.preventDefault(); send.mutate(Object.fromEntries(new FormData(e.currentTarget))); }}>
      <label>
        ¿Qué necesitas?
        <select name="kind">
          {!done && <option value="cambio">Cambiar algo del pedido</option>}
          {!done && <option value="cancelacion">Cancelar el pedido</option>}
          <option value="reclamo">Tengo un problema o reclamo</option>
        </select>
      </label>
      <label>Cuéntanos<textarea name="text" rows={3} maxLength={500} required /></label>
      <p className="muted">Lo revisará un encargado. El pedido sigue igual hasta que te responda.</p>
      <ErrorText error={send.error} />
      <button type="submit" className="button primary wide" disabled={send.isPending}>{send.isPending ? "Enviando…" : "Enviar al encargado"}</button>
    </form>
  );
}
