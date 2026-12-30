import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { admin } from "../api";
import { Drawer, ErrorText } from "../components/ui";
import { quantity, when } from "../format";
import type { Ingredient, Movement } from "../types";

const UNITS = { g: "Gramos (g)", kg: "Kilos (kg)", ml: "Mililitros (ml)", l: "Litros (l)", unidad: "Unidades" };
const KINDS = { compra: "Compra", merma: "Pérdida", conteo: "Conteo" } as const;
const HELP = {
  compra: "Suma lo que llegó.",
  merma: "Resta lo que se dañó, venció o se perdió.",
  conteo: "Escribe cuánto hay de verdad: reemplaza la cantidad actual.",
};
const MOVEMENT = { ...KINDS, consumo: "Pedido", devolucion: "Devuelto por pedido" };

const number = (data: FormData, name: string) => Number(data.get(name) || 0);

export function IngredientDrawer({ item, categories, onClose }: { item: Ingredient | null; categories: string[]; onClose: () => void }) {
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["admin"] });
  const save = useMutation({
    mutationFn: (json: object) => admin(item ? `/ingredients/${item.id}` : "/ingredients", { method: item ? "PATCH" : "POST", json }),
    onSuccess: () => { refresh(); onClose(); },
  });
  const remove = useMutation({
    mutationFn: (id: number) => admin(`/ingredients/${id}`, { method: "DELETE" }),
    onSuccess: () => { refresh(); onClose(); },
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    save.mutate({
      name: data.get("name"),
      category: data.get("category"),
      min_stock: number(data, "min_stock"),
      cost: number(data, "cost"),
      ...(item ? {} : { unit: data.get("unit"), stock: number(data, "stock") }),
    });
  }

  const busy = save.isPending || remove.isPending;
  return (
    <Drawer title={item?.name ?? "Agregar insumo"} onClose={onClose}>
      {item && <StockSection item={item} onSaved={refresh} />}
      {item && <h3 className="section-title">Datos del insumo</h3>}
      <form className="form" onSubmit={submit}>
        <label>Nombre<input name="name" required maxLength={80} defaultValue={item?.name} /></label>
        <label>Categoría<input name="category" required maxLength={80} list="ingredient-categories" defaultValue={item?.category} /></label>
        <datalist id="ingredient-categories">{categories.map((c) => <option key={c} value={c} />)}</datalist>
        {!item && (
          <>
            <label>
              Se mide en (no se puede cambiar después)
              <select name="unit">{Object.entries(UNITS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
            </label>
            <label>Cuánto hay ahora<input name="stock" type="number" inputMode="decimal" min={0} max={10_000_000} step={0.001} /></label>
          </>
        )}
        <label>Avisar cuando quede{item && ` (${item.unit})`}<input name="min_stock" type="number" inputMode="decimal" min={0} max={10_000_000} step={0.001} defaultValue={item?.min_stock} /></label>
        <label>Costo en pesos por {item?.unit ?? "unidad de medida"}<input key={item?.cost} name="cost" type="number" inputMode="decimal" min={0} max={100_000_000} step={0.01} defaultValue={item?.cost} /></label>
        <ErrorText error={save.error ?? remove.error} />
        <button type="submit" className={`button wide ${item ? "" : "primary"}`} disabled={busy}>{save.isPending ? "Guardando…" : "Guardar insumo"}</button>
        {item && (
          <button
            type="button"
            className="button danger wide"
            disabled={busy}
            onClick={() => confirm(`¿Eliminar "${item.name}"? También se quita de las recetas y se borra su historial.`) && remove.mutate(item.id)}
          >
            Eliminar insumo
          </button>
        )}
      </form>
    </Drawer>
  );
}

function StockSection({ item, onSaved }: { item: Ingredient; onSaved: () => void }) {
  const [kind, setKind] = useState<keyof typeof KINDS>("compra");
  const history = useQuery({
    queryKey: ["admin", "inventory", item.id, "movements"],
    queryFn: () => admin<Movement[]>(`/ingredients/${item.id}/movements`),
  });
  const move = useMutation({
    mutationFn: (json: object) => admin(`/ingredients/${item.id}/movements`, { method: "POST", json }),
    onSuccess: onSaved,
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const paid = kind === "compra" && data.get("total_cost");
    move.mutate(
      { kind, quantity: number(data, "quantity"), note: data.get("note"), ...(paid ? { total_cost: Number(paid) } : {}) },
      { onSuccess: () => form.reset() },
    );
  }

  return (
    <>
      <p className="total"><span>Hay</span><strong>{quantity(item.stock, item.unit)}</strong></p>
      <form className="form" onSubmit={submit}>
        <fieldset className="segmented three">
          <legend>Registrar</legend>
          {(Object.keys(KINDS) as (keyof typeof KINDS)[]).map((k) => (
            <label key={k}><input type="radio" name="kind" checked={kind === k} onChange={() => { setKind(k); move.reset(); }} /><span>{KINDS[k]}</span></label>
          ))}
        </fieldset>
        <p className="muted">{HELP[kind]}</p>
        <label>Cantidad ({item.unit})<input name="quantity" type="number" inputMode="decimal" required min={kind === "conteo" ? 0 : 0.001} max={10_000_000} step={0.001} /></label>
        {kind === "compra" && <label>Total pagado en pesos (opcional)<input name="total_cost" type="number" inputMode="decimal" min={0} max={100_000_000} step={0.01} /></label>}
        <label>Nota (opcional)<input name="note" maxLength={200} /></label>
        <ErrorText error={move.error} />
        <button type="submit" className="button primary wide" disabled={move.isPending}>{move.isPending ? "Guardando…" : `Registrar ${KINDS[kind].toLowerCase()}`}</button>
        {move.isSuccess && <p className="muted" role="status">Registrado.</p>}
      </form>
      <h3 className="section-title">Últimos movimientos</h3>
      <ErrorText error={history.error} />
      {history.data?.length === 0 && <p className="muted">Todavía no hay movimientos.</p>}
      <ul className="lines">
        {history.data?.map((m) => (
          <li key={m.id}>
            <span>
              {MOVEMENT[m.kind]}{m.order_number && ` #${m.order_number}`}
              <small className="muted">{when(m.created_at)}{m.note && ` · ${m.note}`}</small>
            </span>
            <span className="num"><strong>{m.quantity > 0 && "+"}{quantity(m.quantity, item.unit)}</strong><small className="muted">quedó {quantity(m.stock_after, item.unit)}</small></span>
          </li>
        ))}
      </ul>
    </>
  );
}
