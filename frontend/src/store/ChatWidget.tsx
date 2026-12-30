import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, FileText, MessageCircle, Paperclip, Send, Trash2, X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api";
import { ErrorText, Photo } from "../components/ui";
import { money } from "../format";
import type { ChatHistory, ChatReply, OrderPaymentInfo, OrderTracking, Product, Role } from "../types";
import { Quantity } from "./StorePage";
import type { Cart } from "./useCart";

interface Bubble {
  role: Role;
  text: string;
  products?: Product[];
  order?: OrderTracking | null;
  menuPdf?: string | null;
}

interface Props {
  cart: Cart;
  count: number;
  total: number;
  change: (id: number, delta: number) => void;
  replaceCart: (cart: Cart) => void;
}

const START = ["Ver carta", "Mis pedidos"];
const RECEIPT = "📎 Comprobante del pedido #"; // igual que el servidor (payments.py)

/** Conversación y datos que recuerda este navegador (cookie de sesión, ver webchat.py). */
export const useSession = (enabled = true) =>
  useQuery({ queryKey: ["chat"], queryFn: () => api<ChatHistory>("/chat"), staleTime: Infinity, enabled,
    refetchInterval: (query) => {
      const chat = query.state.data;
      if (chat?.attended) return 5_000; // responde una persona: puede escribir en cualquier momento
      return chat?.messages.some((m) => m.text.startsWith(RECEIPT)) ? 10_000 : false; // falta que el equipo confirme el pago
    },
  });

const lastReply = (history?: ChatHistory) => Math.max(0, ...(history?.messages ?? []).filter((m) => m.role !== "user" && m.at).map((m) => Date.parse(m.at!)));

export function ChatWidget({ cart, count, total, change, replaceCart }: Props) {
  const [params] = useSearchParams();
  const [open, setOpen] = useState(params.has("chat"));
  const { data: session } = useSession();
  const answered = session?.attended && session.messages.at(-1)?.role === "human";
  const opener = useRef<HTMLButtonElement>(null);
  const close = () => {
    setOpen(false);
    requestAnimationFrame(() => opener.current?.focus());
  };
  return open ? (
    <Chat {...{ cart, count, total, change, replaceCart }} onClose={close} />
  ) : (
    <button ref={opener} type="button" className={`button primary chat-open ${count ? "above-cart" : ""}`} onClick={() => setOpen(true)}>
      <MessageCircle size={20} /> {answered ? "Te respondieron" : "Pedir por chat"}
    </button>
  );
}

function Chat({ cart, count, total, change, replaceCart, onClose }: Props & { onClose: () => void }) {
  const queryClient = useQueryClient();
  const session = useSession();
  const [fresh, setFresh] = useState<Bubble[]>([]); // lo conversado desde que se abrió
  const [options, setOptions] = useState<string[]>(START);
  const [text, setText] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const end = useRef<HTMLDivElement>(null);
  // El historial de esta apertura no cambia aunque la consulta se actualice: lo nuevo ya está en `fresh`
  const [past, setPast] = useState<Bubble[] | null>(null);
  if (past === null && session.data) setPast(session.data.messages);
  const attended = session.data?.attended;

  const send = useMutation({
    mutationFn: (message: string) => api<ChatReply>("/chat", { method: "POST", json: { text: message, cart } }),
    onMutate: (message) => {
      setFresh((list) => [...list, { role: "user", text: message }]);
      setText("");
    },
    onSuccess: (reply, message) => {
      if (reply.text) setFresh((list) => [...list, { role: "assistant", text: reply.text, products: reply.products, order: reply.order, menuPdf: reply.menu_pdf }]);
      setOptions(reply.options);
      replaceCart(reply.cart);
      queryClient.invalidateQueries({ queryKey: ["my-orders"] }); // pudo crear o cancelar uno
      queryClient.setQueryData<ChatHistory>(["chat"], (old) => ({
        messages: [...(old?.messages ?? []), { role: "user", text: message }, ...(reply.text ? [{ role: "assistant" as const, text: reply.text }] : [])],
        profile: reply.profile,
        attended: reply.attended,
        paused: reply.paused,
        receipt_for: reply.receipt_for,
      }));
    },
    onError: (_, message) => {
      setFresh((list) => list.slice(0, -1)); // no llegó: vuelve a la caja para reintentar
      setText(message);
    },
  });
  const newCart = session.data?.cart;
  useEffect(() => { if (newCart) replaceCart(newCart); }, [newCart]);
  const receipt = useMutation({
    mutationFn: ({ order_id, file }: { order_id: string; number: number; file: File }) =>
      api<OrderPaymentInfo>(`/orders/${order_id}/receipt`, { method: "POST", body: file }),
    onSuccess: (payment, { order_id, number }) => {
      setFresh((list) => [...list, { role: "user", text: `${RECEIPT}${number}` }, { role: "assistant", text: payment.note }]);
      setOptions([]);
      queryClient.invalidateQueries({ queryKey: ["my-orders"] });
      queryClient.invalidateQueries({ queryKey: ["order", order_id] });
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["chat"] }),
  });
  const receiptFor = session.data?.receipt_for;
  const busy = send.isPending || receipt.isPending;
  // Lo que escribe el equipo y los avisos del pago llegan con la consulta periódica
  const seen = useRef<number | null>(null);
  useEffect(() => {
    if (!session.data || busy) return; // la respuesta en camino la agrega quien la pidió
    const newest = lastReply(session.data);
    const since = seen.current;
    seen.current = Math.max(newest, since ?? 0);
    if (since === null || newest <= since) return;
    const arrived = session.data.messages.filter((m) => m.role !== "user" && m.at && Date.parse(m.at) > since);
    setFresh((list) => [...list, ...arrived.filter((m) => m.role === "human" || !list.some((b) => b.role === m.role && b.text === m.text))]);
  }, [session.data, busy]);
  const forget = useMutation({
    mutationFn: () => api("/chat", { method: "DELETE" }),
    onSuccess: () => {
      queryClient.setQueryData(["my-orders"], []);
      setPast([]);
      setFresh([]);
      setOptions(START);
      return queryClient.invalidateQueries({ queryKey: ["chat"] });
    },
  });

  const bubbles = [...(past ?? []), ...fresh];
  useEffect(() => { input.current?.focus(); }, []);
  // Con llaves: en Chrome scrollIntoView devuelve una promesa y React la tomaría como función de limpieza
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [bubbles.length, busy, receiptFor?.order_id]);

  const say = (message: string) => {
    if (message.trim() && !busy) send.mutate(message.trim());
    input.current?.focus();
  };
  const submit = (event: FormEvent) => { event.preventDefault(); say(text); };

  return (
    <section className="chat" role="dialog" aria-label="Pedir por chat" onKeyDown={(e) => e.key === "Escape" && onClose()}>
      <header className="chat-head">
        <h2>Haz tu pedido</h2>
        <button
          type="button"
          className="icon-button"
          aria-label="Olvidar mis datos en este navegador"
          title="Olvidar mis datos en este navegador"
          disabled={forget.isPending || busy}
          onClick={() => confirm("¿Borrar la conversación, tu dirección y tu teléfono de este navegador? Los pedidos que ya hiciste siguen en marcha.") && forget.mutate()}
        >
          <Trash2 size={18} />
        </button>
        <button type="button" className="icon-button" aria-label="Cerrar chat" onClick={onClose}><X size={20} /></button>
      </header>

      <div className="chat-log" role="log" aria-live="polite">
        <p className="bubble">Hola 👋 Escribe lo que quieres pedir, por ejemplo “2 hamburguesas y una limonada”.</p>
        {bubbles.map((bubble, i) => (
          <div key={i} className="chat-turn">
            {bubble.role === "human" && <small className="muted">Equipo del restaurante</small>}
            <p className={`bubble ${bubble.role === "user" ? "mine" : bubble.role}`}>{bubble.text}</p>
            {bubble.menuPdf && (
              <a className="last-order" href={bubble.menuPdf} target="_blank" rel="noreferrer">Ver la carta en PDF <FileText size={18} /></a>
            )}
            {!!bubble.products?.length && (
              <ul className="chat-products">
                {bubble.products.map((product) => (
                  <li key={product.id}>
                    <Photo product={product} />
                    <strong>{product.name}</strong>
                    <span className="muted">{money(product.price)}</span>
                    <Quantity product={product} quantity={cart[product.id] ?? 0} onChange={(delta) => change(product.id, delta)} />
                  </li>
                ))}
              </ul>
            )}
            {bubble.order && (
              <Link className="last-order" to={`/pedido/${bubble.order.id}`}>{bubble.order.status === "por_pagar" ? "Ver" : "Seguir"} el pedido #{bubble.order.number} <ArrowRight size={18} /></Link>
            )}
          </div>
        ))}
        {busy && <p className="bubble typing" aria-label="Escribiendo"><span /><span /><span /></p>}
        {attended && <p className="attended" role="status">{session.data?.paused ? "El chat está en pausa por unos minutos. Puedes seguir pidiendo desde la carta." : "Te está atendiendo una persona del equipo. Su respuesta aparecerá aquí."}</p>}
        <ErrorText error={send.error ?? receipt.error ?? forget.error ?? session.error} />
        <div ref={end} />
      </div>

      <footer className="chat-foot">
        {receiptFor && (
          <label className="button primary wide upload chat-receipt">
            <Paperclip size={18} /> {receipt.isPending ? "Revisando tu comprobante…" : `Enviar comprobante del pedido #${receiptFor.number}`}
            <input
              type="file" className="sr-only" accept="image/jpeg,image/png,image/webp,application/pdf" disabled={busy}
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                send.reset();
                if (file) receipt.mutate({ ...receiptFor, file });
              }}
            />
          </label>
        )}
        {options.length > 0 && !busy && !attended && (
          <div className="chips" role="group" aria-label="Respuestas rápidas">
            {options.map((option) => <button key={option} type="button" onClick={() => say(option)}>{option}</button>)}
          </div>
        )}
        {count > 0 && !attended && (options === START || !!bubbles.at(-1)?.products?.length) && !options.includes("Finalizar pedido") && (
          <button type="button" className="button wide chat-cart" disabled={busy} onClick={() => say("Finalizar pedido")}>
            <span>Finalizar pedido ({count})</span><strong>{money(total)}</strong>
          </button>
        )}
        <form onSubmit={submit}>
          <input ref={input} aria-label="Mensaje" placeholder="Escribe tu mensaje" maxLength={500} autoComplete="off" value={text} onChange={(e) => setText(e.target.value)} />
          <button type="submit" className="icon-button send" aria-label="Enviar" disabled={busy || !text.trim()}><Send size={18} /></button>
        </form>
      </footer>
    </section>
  );
}
