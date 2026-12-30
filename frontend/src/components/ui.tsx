import { ChevronLeft, ChevronRight, ImageOff, X } from "lucide-react";
import { useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { STATUS_LABEL } from "../format";
import type { OrderStatus, Product } from "../types";

/** Panel lateral. Usa <dialog>: el navegador maneja foco, Escape y fondo. */
export function Drawer({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className="drawer"
      aria-labelledby={titleId}
      onCancel={(event) => {
        if (event.target !== ref.current) return; // el selector de archivos también emite "cancel"
        event.preventDefault();
        onClose();
      }}
      onMouseDown={(event) => event.target === ref.current && onClose()}
    >
      <div className="drawer-body">
        <header className="drawer-head">
          <h2 id={titleId}>{title}</h2>
          <button type="button" className="icon-button" aria-label="Cerrar" onClick={onClose}>
            <X size={20} />
          </button>
        </header>
        {children}
      </div>
    </dialog>
  );
}

export function Photo({ product }: { product: Pick<Product, "name" | "image_url"> }) {
  const [failed, setFailed] = useState<string | null>(null);
  const url = product.image_url;
  return (
    <div className="photo">
      {url && failed !== url ? (
        <img src={url} alt={product.name} loading="lazy" onError={() => setFailed(url)} />
      ) : (
        <ImageOff size={24} aria-label="Sin foto" />
      )}
    </div>
  );
}

export function StatusBadge({ status }: { status: OrderStatus }) {
  return <span className={`badge ${status}`}>{STATUS_LABEL[status]}</span>;
}

interface PagerProps {
  total: number;
  page: number;
  pageSize: number;
  unit: [one: string, many: string];
  onPage: (page: number) => void;
}

export function Pager({ total, page, pageSize, unit, onPage }: PagerProps) {
  if (!total) return null;
  const pages = Math.ceil(total / pageSize);
  return (
    <footer className="pager">
      <span className="muted">{total} {unit[total === 1 ? 0 : 1]} · Página {Math.min(page, pages)} de {pages}</span>
      <button type="button" className="icon-button" aria-label="Página anterior" disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft size={20} /></button>
      <button type="button" className="icon-button" aria-label="Página siguiente" disabled={page >= pages} onClick={() => onPage(page + 1)}><ChevronRight size={20} /></button>
    </footer>
  );
}

export function ErrorText({ error }: { error: Error | string | null | undefined }) {
  if (!error) return null;
  return (
    <p className="error" role="alert">
      {typeof error === "string" ? error : error.message}
    </p>
  );
}
