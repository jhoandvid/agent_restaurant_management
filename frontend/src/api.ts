import { useQuery } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";

const FIELD_ERRORS: Record<string, string> = {
  phone: "Revisa el número de WhatsApp: solo dígitos, entre 7 y 15.",
  address: "Escribe la dirección de entrega.",
  customer_name: "Escribe tu nombre.",
  name: "Escribe el nombre.",
  price: "El precio debe ser un número entero, sin decimales.",
  category: "Escribe la categoría.",
  quantity: "La cantidad debe ser mayor que cero, con máximo 3 decimales.",
};

export class ApiError extends Error {
  constructor(readonly status: number, message: string, readonly detail?: unknown) {
    super(message);
  }
}

function errorMessage(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return FIELD_ERRORS[detail[0]?.loc?.at(-1)] ?? "Revisa los datos e intenta de nuevo.";
  if (detail && typeof detail === "object" && "message" in detail) return String(detail.message);
  return "El servidor falló. Intenta de nuevo en un momento.";
}

interface Options {
  method?: string;
  json?: unknown;
  body?: BodyInit;
  headers?: Record<string, string>;
}

export async function api<T>(path: string, { method = "GET", json, body, headers = {} }: Options = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: json === undefined ? headers : { ...headers, "Content-Type": "application/json" },
      body: json === undefined ? body : JSON.stringify(json),
    });
  } catch {
    throw new ApiError(0, "No hay conexión con el restaurante. Intenta de nuevo.");
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, errorMessage(data?.detail), data?.detail);
  return data;
}

// ---------------- Sesión del panel (solo dura lo que la pestaña) ----------------
const KEY = "panel-key";
const listeners = new Set<() => void>();

export const getKey = () => sessionStorage.getItem(KEY);

export function setKey(key: string | null) {
  if (key) sessionStorage.setItem(KEY, key);
  else sessionStorage.removeItem(KEY);
  listeners.forEach((notify) => notify());
}

export const useKey = () =>
  useSyncExternalStore((notify) => {
    listeners.add(notify);
    return () => listeners.delete(notify);
  }, getKey);

export async function admin<T>(path: string, options: Options = {}): Promise<T> {
  try {
    return await api<T>(`/admin${path}`, { ...options, headers: { "X-API-Key": getKey() ?? "" } });
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) setKey(null);
    throw error;
  }
}

/** Archivo privado del panel. */
export async function adminFile(path: string): Promise<Blob> {
  const response = await fetch(`/api/admin${path}`, { headers: { "X-API-Key": getKey() ?? "" } });
  if (!response.ok) throw new ApiError(response.status, "No se pudo abrir el archivo.");
  return response.blob();
}

export const useStore = () =>
  useQuery({ queryKey: ["store"], queryFn: () => api<{ name: string; chat: boolean }>("/store"), staleTime: Infinity });

export const useStoreName = () => useStore().data?.name ?? "";
