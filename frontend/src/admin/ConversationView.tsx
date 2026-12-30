import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Check, Hand, Send } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { admin } from "../api";
import { ErrorText, StatusBadge } from "../components/ui";
import { CASE_LABEL, CHANNEL_LABEL, PAUSE_LABEL, contactName, money, readable, times, when } from "../format";
import type { ConversationDetail, Order, OrderStatus } from "../types";
import { StateBadge } from "./ConversationsPage";
import { Attachment } from "./Attachment";
import { OrderDrawer } from "./OrderDrawer";
import { useBot } from "./SettingsPage";

const AUTHOR = { user: "Cliente", assistant: "Bot", human: "Equipo" };

export function ConversationView({ instance, chatId, onClose }: { instance: string; chatId: string; onClose: () => void }) {
  const queryClient = useQueryClient();
  const path = `/conversations/${encodeURIComponent(instance)}/${encodeURIComponent(chatId)}`;
  const botOff = useBot().data?.enabled === false;
  const [text, setText] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const log = useRef<HTMLDivElement>(null);
  const { data, error, isPending } = useQuery({
    queryKey: ["admin", "conversation", instance, chatId],
    queryFn: () => admin<ConversationDetail>(path),
    refetchInterval: 5_000,
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["admin"] });
  const send = useMutation({
    mutationFn: (message: string) => admin<void>(`${path}/messages`, { method: "POST", json: { text: message } }),
    onSuccess: () => { setText(""); return refresh(); },
  });
  const act = useMutation({ mutationFn: (action: "take" | "resolve") => admin<void>(`${path}/${action}`, { method: "POST" }), onSuccess: refresh });
  const update = useMutation({
    mutationFn: ({ order, status }: { order: Order; status: OrderStatus }) => admin<Order>(`/orders/${order.id}`, { method: "PATCH", json: { status } }),
    onSuccess: refresh,
  });

  // Baja al último mensaje al abrir y cuando llega uno nuevo
  const last = data?.messages.at(-1)?.at;
  useEffect(() => { if (log.current) log.current.scrollTop = log.current.scrollHeight; }, [last]);

  const back = <button type="button" className="icon-button inbox-back" aria-label="Volver a la lista" onClick={onClose}><ArrowLeft size={20} /></button>;
  if (!data) {
    return (
      <section className="panel-box conversation">
        <header className="conversation-head">{back}<h2>{isPending ? "Cargando…" : "Conversación"}</h2></header>
        <ErrorText error={error} />
      </section>
    );
  }
  const { conversation: c, messages, orders } = data;
  const order = orders.find((o) => o.id === selected);
  const reply = () => text.trim() && !send.isPending && send.mutate(text.trim());

  return (
    <section className={`panel-box conversation ${c.state}`} aria-label={`Conversación con ${contactName(c)}`}>
      <header className="conversation-head">
        {back}
        <div>
          <h2>{contactName(c)}</h2>
          <p className="muted">{CHANNEL_LABEL[c.channel]}{c.phone && ` · ${c.phone}`}{c.channel !== "whatsapp" && c.phone && " (sin verificar)"}</p>
        </div>
        <StateBadge conversation={c} />
        {!botOff && (c.state === "normal" || c.state === "saturated") && (
          <button type="button" className="button small" disabled={act.isPending} onClick={() => act.mutate("take")}><Hand size={16} /> Tomar chat</button>
        )}
        {(botOff ? c.state === "attention" || !!c.case : c.state !== "normal") && (
          <button type="button" className="button small" disabled={act.isPending} onClick={() => act.mutate("resolve")}>
            <Check size={16} /> {c.case || botOff ? "Marcar resuelto" : "Devolver al bot"}
          </button>
        )}
      </header>
      {c.case && (
        <p className="case-note">
          <strong>{CASE_LABEL[c.case.kind]}{c.case.order_number ? ` · Pedido #${c.case.order_number}` : ""}:</strong> {c.case.reason}
        </p>
      )}
      {c.bot_back && <p className="case-note">Nadie respondió a tiempo y el bot retomó la conversación. El caso sigue abierto; si escribes, el bot vuelve a callar.</p>}
      {c.pause && c.state === "saturated" && (
        <p className="case-note">
          <strong>{PAUSE_LABEL[c.pause.reason]} ({times(c.pause.level)}):</strong> el bot no lee ni responde hasta el {when(c.pause.until)}. Si tomas el chat, lo atiendes tú.
        </p>
      )}
      {orders.length > 0 && (
        <div className="conversation-orders" role="group" aria-label="Pedidos del cliente">
          {orders.map((o) => (
            <button key={o.id} type="button" className="button small" onClick={() => { update.reset(); setSelected(o.id); }}>
              #{o.number} <StatusBadge status={o.status} /> {money(o.total)}
            </button>
          ))}
        </div>
      )}
      <div className="chat-log" role="log" aria-label="Mensajes" tabIndex={0} ref={log}>
        {!messages.length && <p className="muted">El cliente borró la conversación.</p>}
        {messages.map((m, i) => (
          <div key={i} className={`message ${m.role}`}>
            <small className="muted">{AUTHOR[m.role]}{m.at && ` · ${when(m.at)}`}</small>
            <p className="bubble">{readable(m.text, c.channel === "whatsapp" ? ": ábrelo en WhatsApp" : "")}</p>
            {m.file && <Attachment path={`${path}/file?id=${encodeURIComponent(m.file)}`} />}
          </div>
        ))}
      </div>
      <ErrorText error={send.error ?? act.error ?? (order ? null : update.error) ?? error} />
      {data.reachable ? (
        <form className="reply" onSubmit={(e: FormEvent) => { e.preventDefault(); reply(); }}>
          <textarea
            aria-label="Respuesta" placeholder={c.state === "normal" && !botOff ? "Al responder, el bot deja de contestar en este chat" : "Escribe tu respuesta"}
            rows={2} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); reply(); } }}
          />
          <button type="submit" className="button primary" disabled={send.isPending || !text.trim()}><Send size={18} /> {send.isPending ? "Enviando…" : "Enviar"}</button>
        </form>
      ) : (
        <p className="muted reply-off">El cliente borró sus datos en la página, así que ya no puede leer respuestas aquí.</p>
      )}
      {order && <OrderDrawer order={order} busy={update.isPending} error={update.error} onStatus={(status) => update.mutate({ order, status })} onClose={() => setSelected(null)} />}
    </section>
  );
}
