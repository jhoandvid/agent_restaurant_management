import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useEffect, useState } from "react";
import { admin } from "../api";
import { ErrorText, Pager } from "../components/ui";
import { customerName, money, when } from "../format";
import type { Customer, CustomerPage } from "../types";
import { PageTitle } from "./AdminLayout";
import { CustomerDrawer } from "./CustomerDrawer";

const PAGE_SIZE = 25;

export function CustomersPage() {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Customer | null>(null);

  // Espera a que se deje de escribir antes de buscar
  useEffect(() => {
    if (text === q) return;
    const timer = setTimeout(() => { setQ(text); setPage(1); }, 300);
    return () => clearTimeout(timer);
  }, [text, q]);

  const { data, error, isPending } = useQuery({
    queryKey: ["admin", "customers", { q, page }],
    queryFn: () => {
      const params = new URLSearchParams({ q, limit: String(PAGE_SIZE), offset: String((page - 1) * PAGE_SIZE) });
      return admin<CustomerPage>(`/customers?${params}`);
    },
    refetchInterval: 10_000,
    placeholderData: keepPreviousData,
  });

  const customers = data?.items ?? [];
  const total = data?.total ?? 0;

  return (
    <>
      <PageTitle>Clientes</PageTitle>
      <h1>Clientes</h1>
      <p className="muted">Se crean solos con cada mensaje de WhatsApp o pedido de la web.</p>
      <div className="toolbar">
        <div className="search">
          <Search size={18} aria-hidden />
          <input type="search" aria-label="Buscar clientes" placeholder="Nombre, teléfono o dirección" maxLength={80} value={text} onChange={(e) => setText(e.target.value)} />
        </div>
      </div>
      <ErrorText error={error} />
      {isPending && <div className="panel-box skeleton table-skeleton" role="status" aria-label="Cargando clientes" />}
      {data && !customers.length && (
        <div className="panel-box empty-state">
          <p>{q ? "Ningún cliente coincide con la búsqueda." : "Todavía no hay clientes. Aparecerán aquí cuando alguien escriba por WhatsApp o haga un pedido."}</p>
        </div>
      )}
      {customers.length > 0 && (
        <div className="panel-box">
          <table className="orders customers">
            <thead>
              <tr><th>Cliente</th><th>Dirección</th><th className="num">Pedidos</th><th className="num">Total comprado</th><th>Último pedido</th></tr>
            </thead>
            <tbody>
              {customers.map((customer) => (
                <tr key={customer.phone} onClick={() => setSelected(customer)}>
                  <td className="c-customer">
                    <button type="button" className="link">{customerName(customer)}</button>
                    <small className="muted">{customer.phone}</small>
                  </td>
                  <td className="c-address">{customer.address || <span className="muted">Sin dirección</span>}</td>
                  <td className="c-orders num">{customer.orders}<span className="unit"> {customer.orders === 1 ? "pedido" : "pedidos"}</span></td>
                  <td className="c-total num"><strong>{money(customer.spent)}</strong></td>
                  <td className="c-last">{customer.last_order_at ? when(customer.last_order_at) : <span className="muted">Sin pedidos</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Pager total={total} page={page} pageSize={PAGE_SIZE} unit={["cliente", "clientes"]} onPage={setPage} />
      {selected && <CustomerDrawer customer={customers.find((c) => c.phone === selected.phone) ?? selected} onClose={() => setSelected(null)} />}
    </>
  );
}
