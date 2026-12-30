import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Play, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { admin } from "../api";
import { ErrorText } from "../components/ui";
import { readable, when } from "../format";
import type { EvalResult, EvalRun, Evals } from "../types";
import { PageTitle } from "./AdminLayout";

const CHANNEL = { whatsapp: "WhatsApp", web: "Chat web" };
const STATUS = { waiting: "En espera", talking: "Conversando", judging: "El juez está leyendo", error: "Falló", stopped: "Detenida" };
const AUTHOR = { user: "Cliente simulado", assistant: "Bot" };
const score = (value: number) => value.toLocaleString("es-CO", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

export function EvaluatePage() {
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [channel, setChannel] = useState<"whatsapp" | "web" | null>(null);
  const [skipped, setSkipped] = useState<string[]>([]);
  const overview = useQuery({
    queryKey: ["admin", "evals"], queryFn: () => admin<Evals>("/evals"),
    refetchInterval: (query) => (query.state.data?.running ? 3_000 : false),
  });
  const data = overview.data;
  const runId = params.get("prueba") ?? data?.running ?? data?.runs[0]?.id ?? null;
  const run = useQuery({
    queryKey: ["admin", "evals", runId], queryFn: () => admin<EvalRun>(`/evals/${runId}`), enabled: !!runId,
    refetchInterval: (query) => (query.state.data?.status === "running" ? 2_000 : false),
  });
  const open = params.get("cliente");
  const go = (changes: Record<string, string>) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      for (const [name, value] of Object.entries(changes)) value ? next.set(name, value) : next.delete(name);
      return next;
    });

  const target = channel ?? data?.channels[0]?.id;
  const chosen = data?.scenarios.filter((s) => !skipped.includes(s.id)) ?? [];
  const start = useMutation({
    mutationFn: () => admin<EvalRun>("/evals", { method: "POST", json: { channel: target, scenarios: chosen.map((s) => s.id) } }),
    onSuccess: (created) => {
      queryClient.setQueryData(["admin", "evals", created.id], created);
      go({ prueba: created.id, cliente: "" });
      return queryClient.invalidateQueries({ queryKey: ["admin", "evals"], exact: true });
    },
  });
  const stop = useMutation({
    mutationFn: () => admin<void>("/evals/stop", { method: "POST" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin", "evals"] }),
  });
  const busy = !!data?.running || start.isPending;
  const current = run.data;
  const result = current?.results.find((r) => r.scenario === open);

  return (
    <>
      <PageTitle>Evaluar al bot</PageTitle>
      <h1>Evaluar al bot</h1>
      <p className="muted eval-intro">Un cliente simulado le escribe al bot y un juez califica cómo le fue. Usa tu carta, pero no envía mensajes ni crea pedidos reales.</p>
      <ErrorText error={overview.error} />
      {data && (
        <section className="panel-box eval-setup">
          {data.problem && <p className="note">{data.problem}</p>}
          <fieldset className="chips eval-group">
            <legend>Qué bot probar</legend>
            {data.channels.map((c) => (
              <button key={c.id} type="button" aria-pressed={target === c.id} disabled={busy} onClick={() => setChannel(c.id)}>{CHANNEL[c.id]} <span>{c.agent}</span></button>
            ))}
          </fieldset>
          <fieldset className="chips eval-group">
            <legend>Clientes ({chosen.length} de {data.scenarios.length})</legend>
            {data.scenarios.map((s) => (
              <button
                key={s.id} type="button" title={s.about} aria-pressed={!skipped.includes(s.id)} disabled={busy}
                onClick={() => setSkipped((list) => (list.includes(s.id) ? list.filter((i) => i !== s.id) : [...list, s.id]))}
              >{s.name}</button>
            ))}
            <button type="button" className="eval-all" disabled={busy} onClick={() => setSkipped(chosen.length ? data.scenarios.map((s) => s.id) : [])}>{chosen.length ? "Quitar todos" : "Elegir todos"}</button>
          </fieldset>
          <div className="eval-actions">
            {data.running ? (
              <button type="button" className="button danger" disabled={stop.isPending} onClick={() => stop.mutate()}><Square size={18} /> Detener</button>
            ) : (
              <button type="button" className="button primary" disabled={busy || !!data.problem || !chosen.length || !target} onClick={() => start.mutate()}>
                <Play size={18} /> {start.isPending ? "Empezando…" : "Probar el bot"}
              </button>
            )}
            <span className="muted">Tarda unos minutos y consume tu cuenta de Claude: menos clientes, menos gasto.</span>
          </div>
          <ErrorText error={start.error ?? stop.error} />
        </section>
      )}
      {!!data?.runs.length && (
        <label className="eval-history">Resultado
          <select value={runId ?? ""} onChange={(e) => go({ prueba: e.target.value, cliente: "" })}>
            {data.runs.map((r) => (
              <option key={r.id} value={r.id}>
                {when(r.created_at)} · {CHANNEL[r.channel]} ({r.agent}) · {r.status === "running" ? "en curso" : r.average === null ? "sin calificar" : `${score(r.average)} de 5, ${r.passed} de ${r.total} aprobadas`}
              </option>
            ))}
          </select>
        </label>
      )}
      <ErrorText error={run.error} />
      {current && (
        <div className={`inbox ${result ? "has-chat" : ""}`}>
          <section className="inbox-list" aria-label="Conversaciones de la prueba">
            <Totals run={current} />
            <ul className="panel-box chat-rows">
              {current.results.map((r) => (
                <li key={r.scenario}>
                  <button type="button" className="chat-row" aria-current={r.scenario === open ? "true" : undefined} onClick={() => go({ prueba: current.id, cliente: r.scenario })}>
                    <span className="chat-row-head"><strong>{r.name}</strong><ResultBadge result={r} /></span>
                    <span className="muted">{r.about}</span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
          {result ? <Detail key={`${current.id}|${result.scenario}`} result={result} onClose={() => go({ cliente: "" })} /> : (
            <div className="panel-box empty-state inbox-empty"><p>Elige un cliente para ver la conversación y qué dijo el juez.</p></div>
          )}
        </div>
      )}
      {data && !data.runs.length && !current && <div className="panel-box empty-state eval-empty"><p>Todavía no has probado al bot.</p></div>}
    </>
  );
}

function Totals({ run }: { run: EvalRun }) {
  const verdicts = run.results.flatMap((r) => (r.verdict ? [r.verdict] : []));
  if (!verdicts.length) return <p role="status">{run.status === "running" ? "Los clientes están conversando con el bot…" : "No se alcanzó a calificar ninguna conversación."}</p>;
  const average = verdicts.reduce((sum, v) => sum + v.average, 0) / verdicts.length;
  return (
    <p role="status">
      <strong className="eval-average">{score(average)}</strong> de 5 · {verdicts.filter((v) => v.passed).length} de {run.results.length} aprobadas
      {run.status === "running" && ` · ${verdicts.length} calificadas`}
    </p>
  );
}

function ResultBadge({ result: r }: { result: EvalResult }) {
  if (r.verdict) return <span className={`badge ${r.verdict.passed ? "ok" : "out"}`}>{score(r.verdict.average)} · {r.verdict.passed ? "Aprobó" : "No aprobó"}</span>;
  return r.status === "done" ? null : <span className={`badge ${r.status === "error" ? "out" : r.status === "talking" || r.status === "judging" ? "low" : "entregado"}`}>{STATUS[r.status]}</span>;
}

function Detail({ result: r, onClose }: { result: EvalResult; onClose: () => void }) {
  const log = useRef<HTMLDivElement>(null);
  const live = r.status === "talking";
  useEffect(() => { if (live && log.current) log.current.scrollTop = log.current.scrollHeight; }, [live, r.lines.length]);
  const judged = !!r.verdict;
  useEffect(() => { if (judged && log.current) log.current.scrollTop = 0; }, [judged]); // el veredicto va arriba
  return (
    <section className="panel-box conversation" aria-label={`Prueba con ${r.name}`}>
      <header className="conversation-head">
        <button type="button" className="icon-button inbox-back" aria-label="Volver a la lista" onClick={onClose}><ArrowLeft size={20} /></button>
        <div><h2>{r.name}</h2><p className="muted">{r.about}</p></div>
        <ResultBadge result={r} />
      </header>
      <div className="chat-log" role="log" aria-label="Conversación y veredicto" tabIndex={0} ref={log}>
        {r.verdict && (
          <div className="verdict">
            <h3>Lo que dijo el juez</h3>
            <p>{r.verdict.summary}</p>
            <dl>
              {r.verdict.scores.map((s) => (
                <div key={s.id}><dt><strong>{s.score}/5</strong> {s.label}</dt><dd className="muted">{s.reason}</dd></div>
              ))}
            </dl>
            {r.verdict.problems.length > 0 && <h3>Qué mejorar</h3>}
            {r.verdict.problems.map((p, i) => (
              <div key={i} className="verdict-problem">
                <q>{p.quote}</q>
                <p>{p.issue}</p>
                <p><strong>Mejor:</strong> {p.suggestion}</p>
              </div>
            ))}
          </div>
        )}
        <ErrorText error={r.error} />
        {!r.lines.length && !r.error && <p className="muted">{r.status === "stopped" ? "Se detuvo antes de empezar." : "Todavía no empieza."}</p>}
        {r.lines.map((line, i) =>
          line.role === "system" ? <p key={i} className="muted eval-event">{line.text}</p> : (
            <div key={i} className={`message ${line.role}`}>
              <small className="muted">{AUTHOR[line.role]}</small>
              <p className="bubble">{line.role === "user" ? readable(line.text).replace(": ábrelo en WhatsApp", "") : line.text}</p>
            </div>
          ))}
      </div>
    </section>
  );
}
