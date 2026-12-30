import { useQuery } from "@tanstack/react-query";
import { Plus, Search } from "lucide-react";
import { useState } from "react";
import { admin } from "../api";
import { ErrorText } from "../components/ui";
import { money, quantity, stockLevel } from "../format";
import type { Ingredient, InventoryPage as Inventory } from "../types";
import { PageTitle } from "./AdminLayout";
import { IngredientDrawer } from "./IngredientDrawer";

const LEVEL = { out: "Agotado", low: "Comprar", ok: "Suficiente" };

export const useInventory = () =>
  useQuery({ queryKey: ["admin", "inventory"], queryFn: () => admin<Inventory>("/ingredients"), refetchInterval: 10_000 });

export function InventoryPage() {
  const [text, setText] = useState("");
  const [onlyLow, setOnlyLow] = useState(false);
  const [open, setOpen] = useState<number | "new" | null>(null);
  const { data, error, isPending } = useInventory();

  const items = data?.items ?? [];
  const low = items.filter((i) => stockLevel(i) !== "ok");
  const value = items.reduce((sum, i) => sum + Math.max(0, i.stock) * i.cost, 0);
  const query = text.trim().toLowerCase();
  const shown = (onlyLow ? low : items).filter((i) => `${i.name} ${i.category}`.toLowerCase().includes(query));
  const editing = open === "new" ? null : items.find((i) => i.id === open);
  const row = (item: Ingredient) => {
    const level = stockLevel(item);
    return (
      <tr key={item.id} onClick={() => setOpen(item.id)}>
        <td className="c-customer"><button type="button" className="link">{item.name}</button><small className="muted">{item.category}</small></td>
        <td className="c-total num"><strong>{quantity(item.stock, item.unit)}</strong></td>
        <td className="c-min num"><span className="unit">Mínimo: </span>{quantity(item.min_stock, item.unit)}</td>
        <td className="c-cost num">{item.cost ? `${money(item.cost, 2)} / ${item.unit}` : <span className="muted">Sin costo</span>}</td>
        <td className="c-status"><span className={`badge ${level}`}>{LEVEL[level]}</span></td>
      </tr>
    );
  };

  return (
    <>
      <PageTitle>Inventario</PageTitle>
      <div className="page-head">
        <h1>Inventario</h1>
        <button type="button" className="button primary" onClick={() => setOpen("new")}><Plus size={18} /> Agregar insumo</button>
      </div>
      <dl className="stats">
        <div><dt>Insumos</dt><dd>{data ? items.length : "–"}</dd></div>
        <div><dt>Por comprar</dt><dd>{data ? low.length : "–"}</dd></div>
        <div><dt>Valor en bodega</dt><dd>{data ? money(value) : "–"}</dd></div>
      </dl>
      {!!data?.without_recipe.length && (
        <p className="note"><strong>Sin receta, no descuentan inventario:</strong> {data.without_recipe.join(", ")}. Agrégala en Productos, al editar cada uno.</p>
      )}
      <div className="toolbar">
        <div className="search">
          <Search size={18} aria-hidden />
          <input type="search" aria-label="Buscar insumos" placeholder="Nombre o categoría" value={text} onChange={(e) => setText(e.target.value)} />
        </div>
      </div>
      <div className="chips" role="group" aria-label="Existencias">
        <button type="button" aria-pressed={!onlyLow} onClick={() => setOnlyLow(false)}>Todos <span>{items.length}</span></button>
        <button type="button" aria-pressed={onlyLow} onClick={() => setOnlyLow(true)}>Por comprar <span>{low.length}</span></button>
      </div>
      <ErrorText error={error} />
      {isPending && <div className="panel-box skeleton table-skeleton" role="status" aria-label="Cargando inventario" />}
      {data && !shown.length && (
        <div className="panel-box empty-state">
          <p>{!items.length ? "Todavía no hay insumos. Agrega el primero." : query ? "Ningún insumo coincide con la búsqueda." : "No hay nada por comprar."}</p>
        </div>
      )}
      {shown.length > 0 && (
        <div className="panel-box">
          <table className="orders inventory">
            <thead><tr><th>Insumo</th><th className="num">Hay</th><th className="num">Mínimo</th><th className="num">Costo</th><th>Estado</th></tr></thead>
            <tbody>{shown.map(row)}</tbody>
          </table>
        </div>
      )}
      {(open === "new" || editing) && (
        <IngredientDrawer key={open} item={editing ?? null} categories={[...new Set(items.map((i) => i.category))]} onClose={() => setOpen(null)} />
      )}
    </>
  );
}
