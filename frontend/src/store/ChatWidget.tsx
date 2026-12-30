import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, FileText, MessageCircle, Send, Trash2, X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api";
import { ErrorText, Photo } from "../components/ui";
import { money } from "../format";
import type { ChatHistory, ChatReply, OrderTracking, Product, Role } from "../types";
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

/** Conversación y datos que recuerda este navegador (cookie de sesión, ver webchat.py). */
export const useSession = (enabled = true) =>
  useQuery({ queryKey: ["chat"], queryFn: () => api<ChatHistory>("/chat"), staleTime: Infinity, enabled,
    refetchInterval: (query) => (query.state.data?.attended ? 5_000 : false), // responde una persona: puede escribir en cualquier momento
  });

const lastHuman = (history?: ChatHistory) => Math.max(0, ...(history?.messages ?? []).filter((m) => m.role === "human" && m.at).map((m) => Date.parse(m.at!)));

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
  // Lo que escribe el equipo llega con la consulta periódica
  const seenHuman = useRef<number | null>(null);
  useEffect(() => {
    if (!session.data) return;
    const newest = lastHuman(session.data);
    const since = seenHuman.current;
    seenHuman.current = Math.max(newest, since ?? 0);
    if (since === null || newest <= since) return;
    const arrived = session.data.messages.filter((m) => m.role === "human" && m.at && Date.parse(m.at) > since);
    setFresh((list) => [...list, ...arrived]);
  }, [session.data]);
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
      }));
    },
    onError: (_, message) => {
      setFresh((list) => list.slice(0, -1)); // no llegó: vuelve a la caja para reintentar
      setText(message);
    },
  });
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
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [bubbles.length, send.isPending]);

  const say = (message: string) => {
    if (message.trim() && !send.isPending) send.mutate(message.trim());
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
          disabled={forget.isPending || send.isPending}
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
              <Link className="last-order" to={`/pedido/${bubble.order.id}`}>{bubble.order.status === "por_pagar" ? "Pagar" : "Seguir"} el pedido #{bubble.order.number} <ArrowRight size={18} /></Link>
            )}
          </div>
        ))}
        {send.isPending && <p className="bubble typing" aria-label="Escribiendo"><span /><span /><span /></p>}
        {attended && <p className="attended" role="status">{session.data?.paused ? "El chat está en pausa por unos minutos. Puedes seguir pidiendo desde la carta." : "Te está atendiendo una persona del equipo. Su respuesta aparecerá aquí."}</p>}
        <ErrorText error={send.error ?? forget.error ?? session.error} />
        <div ref={end} />
      </div>

      <footer className="chat-foot">
        {options.length > 0 && !send.isPending && !attended && (
          <div className="chips" role="group" aria-label="Respuestas rápidas">
            {options.map((option) => <button key={option} type="button" onClick={() => say(option)}>{option}</button>)}
          </div>
        )}
        {count > 0 && !attended && (options === START || !!bubbles.at(-1)?.products?.length) && !options.includes("Finalizar pedido") && (
          <button type="button" className="button wide chat-cart" disabled={send.isPending} onClick={() => say("Finalizar pedido")}>
            <span>Finalizar pedido ({count})</span><strong>{money(total)}</strong>
          </button>
        )}
        <form onSubmit={submit}>
          <input ref={input} aria-label="Mensaje" placeholder="Escribe tu mensaje" maxLength={500} autoComplete="off" value={text} onChange={(e) => setText(e.target.value)} />
          <button type="submit" className="icon-button send" aria-label="Enviar" disabled={send.isPending || !text.trim()}><Send size={18} /></button>
        </form>
      </footer>
    </section>
  );
}
