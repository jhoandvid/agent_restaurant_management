import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { admin } from "../api";
import { ErrorText } from "../components/ui";
import { when } from "../format";
import type { BotSettings, TelegramStatus } from "../types";
import { PageTitle } from "./AdminLayout";

const KEY = ["admin", "bot-settings"];

export const useBot = () =>
  useQuery({ queryKey: KEY, queryFn: () => admin<BotSettings>("/bot-settings"), refetchInterval: 10_000 });

export function SettingsPage() {
  const queryClient = useQueryClient();
  const { data, error } = useBot();
  const save = useMutation({
    mutationFn: (enabled: boolean) => admin<BotSettings>("/bot-settings", { method: "PUT", json: { enabled } }),
    onSuccess: (saved) => {
      queryClient.setQueryData(KEY, saved);
      return queryClient.invalidateQueries({ queryKey: ["admin"] });
    },
  });
  const enabled = save.isPending ? save.variables : data?.enabled;
  return (
    <>
      <PageTitle>Configuración</PageTitle>
      <h1>Configuración</h1>
      <ErrorText error={error} />
      {data && (
        <section className="form panel-box payment-settings">
          <label className="switch bot-switch">
            <input type="checkbox" role="switch" checked={enabled} disabled={save.isPending} onChange={(e) => save.mutate(e.target.checked)} /> Que el bot conteste los chats
          </label>
          {enabled ? (
            <p className="muted">El bot contesta en Telegram, en WhatsApp y en el chat de la página. Si lo apagas, los mensajes siguen entrando y los atiende tu equipo desde Conversaciones.</p>
          ) : (
            <p className="note" role="status">
              <strong>El bot está apagado{data.off_since && ` (${when(data.off_since)})`}.</strong> Los mensajes siguen entrando. Quien espera respuesta
              aparece en rojo en Conversaciones. Al encenderlo, el bot vuelve a contestar cuando el cliente escriba de nuevo.
            </p>
          )}
          <ErrorText error={save.error} />
        </section>
      )}
      <Telegram />
    </>
  );
}

function Telegram() {
  const { data, error } = useQuery({
    queryKey: ["admin", "telegram"], queryFn: () => admin<TelegramStatus>("/telegram"), refetchInterval: 10_000,
  });
  return (
    <section className="form panel-box payment-settings">
      <h2>Telegram</h2>
      <ErrorText error={error} />
      {data?.state === "open" && <p>Conectado. Los clientes escriben a <a href={`https://t.me/${data.username}`} target="_blank" rel="noreferrer">@{data.username}</a>.</p>}
      {data?.state === "connecting" && <p className="muted">Conectando…</p>}
      {data?.state === "error" && <p className="note">{data.problem}</p>}
      {data?.state === "off" && <p className="muted">Sin conectar. Crea un bot con @BotFather en Telegram, pon su token en TELEGRAM_BOT_TOKEN en el archivo .env y reinicia la app.</p>}
    </section>
  );
}
