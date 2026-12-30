import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { CircleAlert, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { admin } from "../api";
import { ErrorText, Pager } from "../components/ui";
import { CASE_LABEL, CHANNEL_LABEL, STATE_LABEL, contactName, readable, times, waiting } from "../format";
import type { Conversation, ConversationPage, ConversationState } from "../types";
import { PageTitle } from "./AdminLayout";
import { ConversationView } from "./ConversationView";

const PAGE_SIZE = 30;
const FILTERS: ConversationState[] = ["attention", "in_progress", "saturated", "taken", "normal"];
const AUTHOR = { user: "", assistant: "Bot: ", human: "Equipo: " };

export function StateBadge({ conversation: c }: { conversation: Conversation }) {
  if (c.state === "normal") return null;
  return (
    <span className={`badge ${c.state}`}>
      {(c.state === "attention" || c.state === "saturated") && <CircleAlert size={14} aria-hidden />}
      {STATE_LABEL[c.state]}
    </span>
  );
}

export function ConversationsPage() {
  const [params, setParams] = useSearchParams();
  const raw = params.get("estado") as ConversationState | null;
  const state = raw && FILTERS.includes(raw) ? raw : null;
  const q = params.get("q") ?? "";
  const page = Math.max(1, Math.floor(Number(params.get("pagina"))) || 1);
  const [instance = "", ...rest] = (params.get("chat") ?? "").split("|");
  const chatId = rest.join("|");
  const [text, setText] = useState(q);

  const set = (changes: Record<string, string>, replace = true) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      if ("estado" in changes || "q" in changes) next.delete("pagina");
      for (const [name, value] of Object.entries(changes)) value ? next.set(name, value) : next.delete(name);
      return next;
    }, { replace });

  useEffect(() => {
    if (text === q) return;
    const timer = setTimeout(() => set({ q: text }), 300);
    return () => clearTimeout(timer);
  });

  const { data, error, isPending } = useQuery({
    queryKey: ["admin", "conversations", { state, q, page }],
    queryFn: () => {
      const query = new URLSearchParams({ q, state: state ?? "", limit: String(PAGE_SIZE), offset: String((page - 1) * PAGE_SIZE) });
      return admin<ConversationPage>(`/conversations?${query}`);
    },
    refetchInterval: 10_000,
    placeholderData: keepPreviousData,
  });
  const all = Object.values(data?.counts ?? {}).reduce((sum, n) => sum + n, 0);

  return (
    <>
      <PageTitle>Conversaciones</PageTitle>
      <h1>Conversaciones</h1>
      <div className={`inbox ${chatId ? "has-chat" : ""}`}>
        <section className="inbox-list" aria-label="Lista de conversaciones">
          <div className="search">
            <Search size={18} aria-hidden />
            <input type="search" aria-label="Buscar conversaciones" placeholder="Nombre, teléfono o mensaje" maxLength={80} value={text} onChange={(e) => setText(e.target.value)} />
          </div>
          <div className="chips" role="group" aria-label="Estado">
            <button type="button" aria-pressed={!state} onClick={() => set({ estado: "" })}>Todas <span>{all}</span></button>
            {FILTERS.slice(0, 3).map((s) => (
              <button key={s} type="button" aria-pressed={state === s} onClick={() => set({ estado: s })}>{STATE_LABEL[s]} <span>{data?.counts[s] ?? 0}</span></button>
            ))}
          </div>
          <ErrorText error={error} />
          {isPending && <div className="panel-box skeleton table-skeleton" role="status" aria-label="Cargando conversaciones" />}
          {data && !data.items.length && (
            <div className="panel-box empty-state">
              <p>{state === "attention" ? "Nadie está esperando. Todo al día." : q || state ? "Ninguna conversación coincide." : "Todavía no hay conversaciones. Aparecerán cuando escriba el primer cliente."}</p>
            </div>
          )}
          {!!data?.items.length && (
            <ul className="panel-box chat-rows">
              {data.items.map((c) => (
                <li key={`${c.instance}|${c.chat_id}`}>
                  <button
                    type="button"
                    className={`chat-row ${c.state}`}
                    aria-current={c.instance === instance && c.chat_id === chatId ? "true" : undefined}
                    onClick={() => set({ chat: `${c.instance}|${c.chat_id}` }, false)}
                  >
                    <span className="chat-row-head">
                      <strong>{contactName(c)}</strong>
                      <small className="muted">{c.web ? "Web" : CHANNEL_LABEL[c.channel]}</small>
                    </span>
                    {(c.state !== "normal" || c.pause) && (
                      <span className="chat-row-tags">
                        <StateBadge conversation={c} />
                        {c.case && <span className="case-kind">{CASE_LABEL[c.case.kind]}{c.case.order_number ? ` · #${c.case.order_number}` : ""}</span>}
                        {c.bot_back && <span className="case-kind">Lo retomó el bot</span>}
                        {c.pause && <span className="case-kind">{c.state === "saturated" ? `Pausa ${c.pause.level}` : `Saturó ${times(c.pause.level)}`}</span>}
                      </span>
                    )}
                    <span className="chat-row-text">{c.last_role ? AUTHOR[c.last_role] + readable(c.last_text) : c.case?.reason}</span>
                    {c.waiting_since ? <small className="waiting">Espera hace {waiting(c.waiting_since)}</small> : c.last_at && <small className="muted">Hace {waiting(c.last_at)}</small>}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {(data?.total ?? 0) > PAGE_SIZE && <Pager total={data!.total} page={page} pageSize={PAGE_SIZE} unit={["conversación", "conversaciones"]} onPage={(p) => set({ pagina: String(p) })} />}
        </section>
        {chatId ? (
          <ConversationView key={`${instance}|${chatId}`} instance={instance} chatId={chatId} onClose={() => set({ chat: "" })} />
        ) : (
          <div className="panel-box empty-state inbox-empty"><p>Elige una conversación para leerla y responder.</p></div>
        )}
      </div>
    </>
  );
}
