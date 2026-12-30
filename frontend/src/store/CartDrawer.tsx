import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { ApiError, api } from "../api";
import { Drawer, ErrorText } from "../components/ui";
import { money } from "../format";
import type { Delivery, OrderTracking, Product, Profile } from "../types";
import { Quantity } from "./StorePage";

interface Props {
  profile?: Profile; // de un pedido anterior en este navegador
  lines: { product: Product; quantity: number }[];
  total: number;
  change: (id: number, delta: number) => void;
  remove: (ids: number[]) => void;
  clear: () => void;
  onClose: () => void;
}

export function CartDrawer({ profile, lines, total, change, remove, clear, onClose }: Props) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [delivery, setDelivery] = useState<Delivery>("domicilio");
  const [notice, setNotice] = useState("");

  const send = useMutation({
    mutationFn: (json: object) => api<OrderTracking>("/orders", { method: "POST", json }),
    onSuccess: (order) => {
      clear();
      queryClient.invalidateQueries({ queryKey: ["chat"] });
      queryClient.invalidateQueries({ queryKey: ["my-orders"] });
      navigate(`/pedido/${order.id}`);
    },
    onError: (error) => {
      if (!(error instanceof ApiError) || error.status !== 409) return;
      // La carta cambió: se espera a la nueva antes de dejar enviar otra vez
      const refreshed = queryClient.invalidateQueries({ queryKey: ["products"] });
      const { product_ids: ids } = error.detail as { product_ids?: number[] };
      if (!ids) {
        setNotice(error.message);
        return refreshed;
      }
      const names = lines.filter((l) => ids.includes(l.product.id)).map((l) => l.product.name);
      setNotice(`Ya no está disponible: ${names.join(", ")}. Lo quitamos de tu pedido; revísalo antes de enviarlo.`);
      remove(ids);
      return refreshed;
    },
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setNotice("");
    send.mutate({
      ...Object.fromEntries(new FormData(event.currentTarget)),
      items: lines.map((l) => ({ product_id: l.product.id, quantity: l.quantity })),
      expected_total: total, // el servidor lo recalcula y rechaza el pedido si no coincide
    });
  }

  return (
    <Drawer title="Tu pedido" onClose={onClose}>
      <ErrorText error={notice} />
      {!lines.length && <p className="muted">Aún no has agregado nada.</p>}
      <ul className="lines">
        {lines.map(({ product, quantity }) => (
          <li key={product.id}>
            <div>
              {product.name}
              <small className="muted">{money(product.price * quantity)}</small>
            </div>
            <Quantity product={product} quantity={quantity} onChange={(d) => change(product.id, d)} />
          </li>
        ))}
      </ul>
      {lines.length > 0 && (
        <form className="form" onSubmit={submit}>
          <p className="total"><span>Total</span><strong>{money(total)}</strong></p>
          <fieldset className="segmented">
            <legend>Entrega</legend>
            {(["domicilio", "recoger"] as const).map((value) => (
              <label key={value}>
                <input type="radio" name="delivery" value={value} checked={delivery === value} onChange={() => setDelivery(value)} />
                <span>{value === "domicilio" ? "Domicilio" : "Recoger"}</span>
              </label>
            ))}
          </fieldset>
          <label>Nombre<input name="customer_name" required maxLength={80} autoComplete="name" defaultValue={profile?.name} /></label>
          <label>WhatsApp<input name="phone" type="tel" required maxLength={25} autoComplete="tel" placeholder="300 123 4567" defaultValue={profile?.phone} /></label>
          {delivery === "domicilio" && (
            <label>Dirección<input name="address" required maxLength={200} autoComplete="street-address" defaultValue={profile?.address} /></label>
          )}
          <label>Notas (opcional)<textarea name="notes" maxLength={300} rows={2} placeholder="Sin cebolla, timbre dañado…" /></label>
          {!notice && <ErrorText error={send.error} />}
          <button type="submit" className="button primary wide" disabled={send.isPending}>
            {send.isPending ? "Enviando…" : "Hacer pedido"}
          </button>
        </form>
      )}
    </Drawer>
  );
}
