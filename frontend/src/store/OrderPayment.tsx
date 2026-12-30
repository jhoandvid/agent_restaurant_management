import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Upload } from "lucide-react";
import { api } from "../api";
import { ErrorText } from "../components/ui";
import { money } from "../format";
import type { OrderPaymentInfo, OrderTracking } from "../types";

/** Datos para pagar y envío del comprobante. Solo en el navegador donde se hizo el pedido. */
export function OrderPayment({ order }: { order: OrderTracking }) {
  const queryClient = useQueryClient();
  const key = ["order-payment", order.id];
  // El estado va en la clave para volver a leer el aviso cuando el equipo revisa
  const { data, error } = useQuery({ queryKey: [...key, order.payment, order.total], queryFn: () => api<OrderPaymentInfo>(`/orders/${order.id}/payment`) });
  const send = useMutation({
    mutationFn: (file: File) => api<OrderPaymentInfo>(`/orders/${order.id}/receipt`, { method: "POST", body: file }),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: key });
      queryClient.invalidateQueries({ queryKey: ["my-orders"] });
      return queryClient.invalidateQueries({ queryKey: ["order", order.id] });
    },
  });
  if (!data) return <ErrorText error={error} />;
  const note = data.note && <p className={`payment-note ${data.state}`} role="status">{data.note}</p>;
  if (order.status !== "por_pagar") return note || null;
  return (
    <section className="payment" aria-label="Pago">
      {note}
      {data.state !== "en_revision" && (
        <>
          <h3>Paga {money(order.total)} para confirmar tu pedido</h3>
          {data.accounts.length ? (
            <ul className="accounts">
              {data.accounts.map((a) => <li key={`${a.method}${a.number}`}><span className="muted">{a.method}</span><strong>{a.number}</strong><span>A nombre de {a.holder}</span></li>)}
            </ul>
          ) : <p>El equipo te pasará los datos para pagar.</p>}
          {data.instructions && <p>{data.instructions}</p>}
        </>
      )}
      <ErrorText error={send.error} />
      <label className={`button wide ${data.state === "en_revision" ? "" : "primary"} upload`}>
        <Upload size={18} /> {send.isPending ? "Enviando…" : data.state === "en_revision" ? "Enviar otro comprobante" : "Enviar comprobante"}
        <input
          type="file" className="sr-only" accept="image/jpeg,image/png,image/webp,application/pdf" disabled={send.isPending}
          onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ""; if (file) send.mutate(file); }}
        />
      </label>
      <p className="muted">Foto, captura o PDF de máximo 5 MB.</p>
    </section>
  );
}
