import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MessageCircle } from "lucide-react";
import { useState, type FormEvent } from "react";
import { admin } from "../api";
import { Drawer, ErrorText, Pager, StatusBadge } from "../components/ui";
import { customerName, money, whatsapp, when } from "../format";
import type { Customer, OrderPage } from "../types";

const PAGE_SIZE = 10;

export function CustomerDrawer({ customer, onClose }: { customer: Customer; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  const orders = useQuery({
    queryKey: ["admin", "orders", { phone: customer.phone, page }],
    queryFn: () => admin<OrderPage>(`/orders?phone=${customer.phone}&limit=${PAGE_SIZE}&offset=${(page - 1) * PAGE_SIZE}`),
  });
  const save = useMutation({
    mutationFn: (json: object) => admin<Customer>(`/customers/${customer.phone}`, { method: "PATCH", json }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin", "customers"] }),
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    // Solo lo que se tocó: el cliente pudo escribir un dato nuevo mientras la ficha estaba abierta
    const edited = (["name", "address"] as const).filter((field) => {
      const input = event.currentTarget.elements.namedItem(field) as HTMLInputElement;
      return input.value !== input.defaultValue;
    });
    save.mutate(Object.fromEntries(edited.map((field) => [field, data.get(field)])));
  }

  return (
    <Drawer title={customerName(customer)} onClose={onClose}>
      <dl className="details">
        <div><dt>Teléfono</dt><dd>{customer.phone}</dd></div>
        {customer.whatsapp_name && <div><dt>Perfil</dt><dd>{customer.whatsapp_name}</dd></div>}
        {customer.last_message_at && <div><dt>Escribió</dt><dd>{when(customer.last_message_at)}</dd></div>}
      </dl>
      <a className="button wide" href={whatsapp(customer.phone)} target="_blank" rel="noreferrer"><MessageCircle size={18} /> Escribir por WhatsApp</a>
      <form className="form customer-form" onSubmit={submit}>
        <label>Nombre<input key={customer.name} name="name" maxLength={80} defaultValue={customer.name} /></label>
        <label>Dirección<input key={customer.address} name="address" maxLength={200} defaultValue={customer.address} /></label>
        <ErrorText error={save.error} />
        <button type="submit" className="button primary wide" disabled={save.isPending}>{save.isPending ? "Guardando…" : "Guardar datos"}</button>
        {save.isSuccess && <p className="muted" role="status">Datos guardados.</p>}
      </form>
      <h3>Historial de pedidos</h3>
      <ErrorText error={orders.error} />
      {orders.data?.total === 0 && <p className="muted">Todavía no ha hecho pedidos.</p>}
      <ul className="lines">
        {orders.data?.items.map((order) => (
          <li key={order.id}>
            <span>
              <strong>#{order.number}</strong> <StatusBadge status={order.status} />
              <small className="muted">{when(order.created_at)}</small>
              <small>{order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</small>
            </span>
            <span>{money(order.total)}</span>
          </li>
        ))}
      </ul>
      {(orders.data?.total ?? 0) > PAGE_SIZE && (
        <Pager total={orders.data!.total} page={page} pageSize={PAGE_SIZE} unit={["pedido", "pedidos"]} onPage={setPage} />
      )}
    </Drawer>
  );
}
