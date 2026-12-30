import { MessageCircle } from "lucide-react";
import { Drawer, ErrorText, StatusBadge } from "../components/ui";
import { STATUSES, STATUS_LABEL, money, nextStep, unpaid, whatsapp, when } from "../format";
import type { Order, OrderStatus } from "../types";
import { PaymentReview } from "./PaymentReview";

interface Props {
  order: Order;
  busy: boolean;
  error: Error | null;
  onStatus: (status: OrderStatus) => void;
  onClose: () => void;
}

export function OrderDrawer({ order, busy, error, onStatus, onClose }: Props) {
  const next = nextStep(order);
  return (
    <Drawer title={`Pedido #${order.number}`} onClose={onClose}>
      <p className="row"><StatusBadge status={order.status} /><span className="muted">{when(order.created_at)}</span></p>
      <dl className="details">
        <div><dt>Cliente</dt><dd>{order.customer_name}</dd></div>
        <div><dt>Teléfono</dt><dd>{order.phone}</dd></div>
        <div><dt>Entrega</dt><dd>{order.delivery === "domicilio" ? order.address : "Recoge en el local"}</dd></div>
      </dl>
      {order.notes && <p className="note"><strong>Nota:</strong> {order.notes}</p>}
      <a className="button wide" href={whatsapp(order.phone)} target="_blank" rel="noreferrer"><MessageCircle size={18} /> Escribir por WhatsApp</a>
      <ul className="lines">
        {order.items.map((item) => (
          <li key={`${item.product_id}-${item.price}`}><span>{item.quantity} × {item.name}</span><span>{money(item.price * item.quantity)}</span></li>
        ))}
      </ul>
      <p className="total"><span>Total</span><strong>{money(order.total)}</strong></p>
      {order.payment && <PaymentReview order={order} />}
      <div className="form">
        <ErrorText error={error} />
        {next && <button type="button" className="button primary wide" disabled={busy} onClick={() => onStatus(next.status)}>{next.label}</button>}
        <label>
          Cambiar estado
          <select value={order.status} disabled={busy} onChange={(e) => onStatus(e.target.value as OrderStatus)}>
            {STATUSES.filter((s) => s === order.status || s === "cancelado" || (s === "por_pagar") === unpaid(order)).map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
          </select>
        </label>
      </div>
    </Drawer>
  );
}
