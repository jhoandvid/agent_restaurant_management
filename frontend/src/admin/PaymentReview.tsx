import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, FileText, TriangleAlert } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { admin, adminFile } from "../api";
import { ErrorText } from "../components/ui";
import { PAYMENT_LABEL, money, when } from "../format";
import type { Order, Receipt } from "../types";

/** El comprobante no tiene enlace público: se descarga con la clave del panel. */
function ReceiptFile({ receipt }: { receipt: Receipt }) {
  const { data: file, error } = useQuery({ queryKey: ["admin", "receipt", receipt.id], queryFn: () => adminFile(`/receipts/${receipt.id}/file`), staleTime: Infinity });
  const [url, setUrl] = useState<string>();
  useEffect(() => {
    if (!file) return;
    const created = URL.createObjectURL(file);
    setUrl(created);
    return () => URL.revokeObjectURL(created);
  }, [file]);
  if (error) return <ErrorText error={error} />;
  if (!url) return <div className="skeleton receipt-loading" role="status" aria-label="Cargando comprobante" />;
  return (
    <a className={receipt.mime === "application/pdf" ? "button wide" : "receipt-image"} href={url} target="_blank" rel="noreferrer">
      {receipt.mime === "application/pdf" ? <><FileText size={18} /> Abrir PDF</> : <img src={url} alt="Comprobante enviado por el cliente" />}
    </a>
  );
}

function ReceiptCard({ receipt }: { receipt: Receipt }) {
  const r = receipt.reading;
  return (
    <li className="receipt">
      <small className="muted">Recibido {when(receipt.created_at)}</small>
      <ReceiptFile receipt={receipt} />
      {receipt.issues.map((issue) => <p key={issue} className="receipt-issue"><TriangleAlert size={16} aria-hidden /> {issue}</p>)}
      {r && !receipt.issues.length && <p className="receipt-ok"><Check size={16} aria-hidden /> El valor y quien recibe coinciden.</p>}
      {r ? (
        <dl className="details">
          <div><dt>Valor</dt><dd>{r.amount ? money(r.amount) : "No se ve"}</dd></div>
          <div><dt>Recibe</dt><dd>{[r.recipient_name, r.recipient_account].filter(Boolean).join(" · ") || "No se ve"}</dd></div>
          {r.reference && <div><dt>Referencia</dt><dd>{r.reference}</dd></div>}
          {r.date && <div><dt>Fecha</dt><dd>{r.date}</dd></div>}
        </dl>
      ) : <p className="muted">No se leyó automáticamente. Compara tú el valor y quién recibe.</p>}
    </li>
  );
}

/** Una persona confirma que el dinero llegó; solo entonces el pedido entra a cocina. */
export function PaymentReview({ order }: { order: Order }) {
  const queryClient = useQueryClient();
  const [rejecting, setRejecting] = useState(false);
  const { data: receipts, error } = useQuery({
    queryKey: ["admin", "receipts", order.id], queryFn: () => admin<Receipt[]>(`/orders/${order.id}/receipts`), refetchInterval: order.status === "por_pagar" ? 10_000 : false,
  });
  const review = useMutation({
    mutationFn: (json: { approved: boolean; reason?: string }) => admin<{ order: Order; notified: boolean }>(`/orders/${order.id}/payment`, { method: "POST", json: { ...json, total: order.total } }),
    onSuccess: () => setRejecting(false),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["admin"] }),
  });
  const approve = () => {
    const message = receipts?.length ? `¿Ya viste los ${money(order.total)} en la cuenta? El pedido #${order.number} entrará a cocina.` : `No hay comprobante. ¿Confirmas que recibiste ${money(order.total)}?`;
    if (confirm(message)) review.mutate({ approved: true });
  };
  const reject = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    review.mutate({ approved: false, reason: String(new FormData(event.currentTarget).get("reason")) });
  };

  return (
    <section className="payment-review" aria-label="Pago">
      <h3>Pago: {PAYMENT_LABEL[order.payment]}</h3>
      <ErrorText error={error} />
      {receipts && !receipts.length && <p className="muted">El cliente todavía no envía el comprobante.</p>}
      {!!receipts?.length && <ul className="receipts">{receipts.map((r) => <ReceiptCard key={r.id} receipt={r} />)}</ul>}
      <ErrorText error={review.error} />
      {review.data && (
        <p className="note" role="status">{review.data.notified ? "Le avisamos al cliente." : "Quedó guardado, pero no se le pudo avisar al cliente. Escríbele tú."}</p>
      )}
      {order.status === "por_pagar" && (rejecting ? (
        <form className="form" onSubmit={reject}>
          <label>¿Qué no coincide? Se lo diremos al cliente
            <textarea name="reason" rows={2} maxLength={300} required autoFocus placeholder="El dinero no aparece en la cuenta" />
          </label>
          <div className="row">
            <button type="submit" className="button danger" disabled={review.isPending}>Avisar al cliente</button>
            <button type="button" className="button" onClick={() => setRejecting(false)}>Volver</button>
          </div>
        </form>
      ) : (
        <div className="row">
          <button type="button" className="button primary" disabled={review.isPending || !receipts} onClick={approve}><Check size={18} /> Pago validado</button>
          <button type="button" className="button danger" disabled={review.isPending} onClick={() => setRejecting(true)}>No coincide</button>
        </div>
      ))}
    </section>
  );
}
