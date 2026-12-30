import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { admin } from "../api";
import { ErrorText } from "../components/ui";
import type { Account, PaymentSettings } from "../types";
import { PageTitle } from "./AdminLayout";

const READER = {
  api: "El sistema lee cada comprobante y le avisa al cliente si el valor o quien recibe no coinciden. Tú confirmas que el dinero llegó.",
  personal: "Modo de prueba: los comprobantes se leen con tu suscripción de Claude solo en localhost o desde tu propio chat. Los demás los comparas tú.",
  "": "La lectura automática está apagada: falta ANTHROPIC_API_KEY en .env. Los comprobantes se reciben igual y los comparas tú.",
};
const EMPTY: Account = { method: "", number: "", holder: "" };

export function PaymentsPage() {
  const { data, error } = useQuery({
    queryKey: ["admin", "payment-settings"], queryFn: () => admin<PaymentSettings>("/payment-settings"), refetchOnWindowFocus: false,
  });
  return (
    <>
      <PageTitle>Pagos</PageTitle>
      <h1>Pagos</h1>
      <ErrorText error={error} />
      {data && <Settings saved={data} />}
    </>
  );
}

function Settings({ saved }: { saved: PaymentSettings }) {
  const queryClient = useQueryClient();
  const [enabled, setEnabled] = useState(saved.enabled);
  const [accounts, setAccounts] = useState<Account[]>(saved.accounts.length ? saved.accounts : [EMPTY]);
  const [instructions, setInstructions] = useState(saved.instructions);
  const save = useMutation({
    mutationFn: () => admin<void>("/payment-settings", { method: "PUT", json: { enabled, accounts: accounts.filter((a) => a.method || a.number || a.holder), instructions } }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin", "payment-settings"] }),
  });
  const change = (index: number, field: keyof Account, value: string) => {
    save.reset();
    setAccounts((list) => list.map((a, i) => (i === index ? { ...a, [field]: value } : a)));
  };
  return (
    <form className="form panel-box payment-settings" onSubmit={(e: FormEvent) => { e.preventDefault(); save.mutate(); }}>
      <label className="switch">
        <input type="checkbox" role="switch" checked={enabled} onChange={(e) => { save.reset(); setEnabled(e.target.checked); }} /> Pedir el pago antes de preparar
      </label>
      <p className="muted">Al confirmar un pedido, el bot envía estos datos. El pedido entra a cocina cuando alguien del equipo valida el pago.</p>
      {accounts.map((a, i) => (
        <fieldset key={i} className="account">
          <legend>Cuenta {i + 1}</legend>
          <label>Medio<input required={enabled} maxLength={80} placeholder="Nequi" value={a.method} onChange={(e) => change(i, "method", e.target.value)} /></label>
          <label>Número o llave<input required={enabled} maxLength={80} placeholder="300 123 4567" value={a.number} onChange={(e) => change(i, "number", e.target.value)} /></label>
          <label>A nombre de<input required={enabled} maxLength={80} placeholder="Como aparece en el banco" value={a.holder} onChange={(e) => change(i, "holder", e.target.value)} /></label>
          {accounts.length > 1 && (
            <button type="button" className="icon-button" aria-label={`Quitar cuenta ${i + 1}`} onClick={() => { save.reset(); setAccounts((list) => list.filter((_, n) => n !== i)); }}><Trash2 size={18} /></button>
          )}
        </fieldset>
      ))}
      {accounts.length < 6 && <button type="button" className="button" onClick={() => setAccounts((list) => [...list, EMPTY])}><Plus size={18} /> Agregar otra cuenta</button>}
      <label>Indicaciones (opcional)<textarea rows={2} maxLength={300} placeholder="Escribe tu número de pedido en la descripción" value={instructions} onChange={(e) => { save.reset(); setInstructions(e.target.value); }} /></label>
      <p className="note">
        {READER[saved.reader]}
        {saved.reader === "personal" && !saved.reads_own_chat && " Para probar por chat, pon solo tu id en TELEGRAM_ALLOWED_IDS o tu número en AGENT_ALLOWED_NUMBERS."}
      </p>
      <ErrorText error={save.error} />
      {save.isSuccess && <p role="status">Cambios guardados.</p>}
      <button type="submit" className="button primary" disabled={save.isPending}>{save.isPending ? "Guardando…" : "Guardar"}</button>
    </form>
  );
}
