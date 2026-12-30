import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Banknote, Boxes, ClipboardList, ExternalLink, FlaskConical, LogOut, MessagesSquare, Settings, Users, UtensilsCrossed } from "lucide-react";
import { type FormEvent } from "react";
import { Link, NavLink, Outlet } from "react-router";
import { ApiError, admin, api, setKey, useKey, useStoreName } from "../api";
import { SHOW_INVENTORY } from "../features";
import { ErrorText } from "../components/ui";
import type { Summary } from "../types";
import { useBot } from "./SettingsPage";

const REFRESH_MS = 10_000;

function startOfToday(): string {
  const date = new Date();
  date.setHours(0, 0, 0, 0);
  return date.toISOString();
}

export const useSummary = () =>
  useQuery({
    queryKey: ["admin", "summary"],
    queryFn: () => admin<Summary>(`/summary?since=${startOfToday()}`),
    refetchInterval: REFRESH_MS,
  });

/** Título de la pestaña: si alguien espera atención, se ve aunque el panel esté en segundo plano. */
export function PageTitle({ children }: { children: string }) {
  const waiting = useSummary().data?.attention;
  return <title>{waiting ? `🔴 ${waiting} · ${children}` : children}</title>;
}

function Login() {
  const name = useStoreName();
  const login = useMutation({
    mutationFn: async (key: string) => {
      await api(`/admin/summary?since=${startOfToday()}`, { headers: { "X-API-Key": key } });
      return key;
    },
    onSuccess: setKey,
  });
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    login.mutate(String(new FormData(event.currentTarget).get("key")).trim());
  };
  const wrong = login.error instanceof ApiError && login.error.status === 401;
  return (
    <main className="login">
      <title>Administración</title>
      <form className="form" onSubmit={submit}>
        <div>
          <h1>Administración</h1>
          <p className="muted">{name}</p>
        </div>
        <label>Clave de acceso<input name="key" type="password" required autoFocus autoComplete="current-password" /></label>
        <p className="muted">Es el valor de APP_API_KEY en el archivo .env.</p>
        <ErrorText error={wrong ? "La clave no es correcta." : login.error} />
        <button type="submit" className="button primary wide" disabled={login.isPending}>Entrar</button>
      </form>
    </main>
  );
}

function Shell() {
  const name = useStoreName();
  const queryClient = useQueryClient();
  const { data: summary } = useSummary();
  const { data: bot } = useBot();
  const logout = () => {
    setKey(null);
    queryClient.removeQueries({ queryKey: ["admin"] });
  };
  return (
    <div className="admin">
      <aside className="sidebar">
        <p className="brand">{name}</p>
        <nav aria-label="Secciones">
          <NavLink to="/panel" end>
            <ClipboardList size={20} /> Pedidos
            {!!summary?.active && <span className="count" title="Pedidos por atender">{summary.active}</span>}
            {!!summary?.payments && <span className="count alert" title="Pagos por validar">{summary.payments}</span>}
          </NavLink>
          <NavLink to="/panel/conversaciones">
            <MessagesSquare size={20} /> Conversaciones
            {!!summary?.attention && <span className="count alert" title="Requieren atención">{summary.attention}</span>}
          </NavLink>
          <NavLink to="/panel/clientes"><Users size={20} /> Clientes</NavLink>
          <NavLink to="/panel/productos"><UtensilsCrossed size={20} /> Productos</NavLink>
          <NavLink to="/panel/pagos"><Banknote size={20} /> Pagos</NavLink>
          {SHOW_INVENTORY && (
            <NavLink to="/panel/inventario">
              <Boxes size={20} /> Inventario
              {!!summary?.low_stock && <span className="count" title="Insumos por comprar">{summary.low_stock}</span>}
            </NavLink>
          )}
          <NavLink to="/panel/evaluar"><FlaskConical size={20} /> Evaluar al bot</NavLink>
          <NavLink to="/panel/configuracion"><Settings size={20} /> Configuración</NavLink>
        </nav>
        <div className="sidebar-foot">
          <a href="/" target="_blank" rel="noreferrer"><ExternalLink size={20} /> <span>Ver carta</span></a>
          <button type="button" onClick={logout}><LogOut size={20} /> <span>Salir</span></button>
        </div>
      </aside>
      <main className="admin-main">
        {bot?.enabled === false && <Link className="bot-off" to="/panel/configuracion">El bot está apagado: todos los chats los atiende el equipo.</Link>}
        <Outlet />
      </main>
    </div>
  );
}

export function AdminLayout() {
  return useKey() ? <Shell /> : <Login />;
}
