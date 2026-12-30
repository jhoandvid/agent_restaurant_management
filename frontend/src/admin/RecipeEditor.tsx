import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { admin } from "../api";
import { ErrorText } from "../components/ui";
import { money } from "../format";
import type { Ingredient, Product, RecipeItem } from "../types";
import { useInventory } from "./InventoryPage";

/** Qué insumos gasta cada unidad vendida del producto. */
export function RecipeEditor({ product }: { product: Product }) {
  const inventory = useInventory();
  const recipe = useQuery({
    queryKey: ["admin", "recipe", product.id],
    queryFn: () => admin<RecipeItem[]>(`/products/${product.id}/recipe`),
    staleTime: Infinity, // no recargar encima de lo que se está editando
    gcTime: 0,
  });
  return (
    <section>
      <h3 className="section-title">Receta</h3>
      <p className="muted">Lo que gasta cada unidad vendida. Se descuenta del inventario cuando el pedido pasa a preparación.</p>
      <ErrorText error={inventory.error ?? recipe.error} />
      {inventory.data && recipe.data && <Editor product={product} ingredients={inventory.data.items} initial={recipe.data} />}
    </section>
  );
}

function Editor({ product, ingredients, initial }: { product: Product; ingredients: Ingredient[]; initial: RecipeItem[] }) {
  const queryClient = useQueryClient();
  // La cantidad es texto mientras se escribe ("0." todavía no es un número válido)
  const [lines, setLines] = useState(() => initial.map((i) => ({ id: i.ingredient_id, quantity: String(i.quantity) })));
  const byId = new Map(ingredients.map((i) => [i.id, i]));
  const known = lines.filter((l) => byId.has(l.id)); // otro usuario pudo borrar un insumo
  const cost = known.reduce((sum, l) => sum + Number(l.quantity) * byId.get(l.id)!.cost, 0);
  const incomplete = known.some((l) => !byId.get(l.id)!.cost);

  const save = useMutation({
    mutationFn: () =>
      admin(`/products/${product.id}/recipe`, {
        method: "PUT",
        json: { items: known.map((l) => ({ ingredient_id: l.id, quantity: Number(l.quantity) })) },
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin", "inventory"] }),
  });
  const change = (next: typeof lines) => { save.reset(); setLines(next); };
  const submit = (event: FormEvent) => { event.preventDefault(); save.mutate(); };

  return (
    <form className="form" onSubmit={submit}>
      <ul className="lines">
        {known.map((line) => {
          const item = byId.get(line.id)!;
          return (
            <li key={line.id}>
              <span>{item.name}</span>
              <span className="recipe-quantity">
                <input
                  type="number" inputMode="decimal" required min={0.001} max={10_000_000} step={0.001}
                  aria-label={`Cantidad de ${item.name} en ${item.unit}`}
                  value={line.quantity}
                  onChange={(e) => change(lines.map((l) => (l.id === line.id ? { ...l, quantity: e.target.value } : l)))}
                />
                <span className="muted">{item.unit}</span>
                <button type="button" className="icon-button" aria-label={`Quitar ${item.name}`} onClick={() => change(lines.filter((l) => l.id !== line.id))}><Trash2 size={18} /></button>
              </span>
            </li>
          );
        })}
      </ul>
      <label>
        Agregar insumo
        <select value="" onChange={(e) => change([...lines, { id: Number(e.target.value), quantity: "" }])}>
          <option value="" disabled>Elige un insumo</option>
          {ingredients.filter((i) => !lines.some((l) => l.id === i.id)).map((i) => <option key={i.id} value={i.id}>{i.name} ({i.unit})</option>)}
        </select>
      </label>
      {cost > 0 && (
        <p>
          Costo de materia prima: <strong>{money(cost)}</strong> de {money(product.price)}
          {incomplete && <span className="muted"> (faltan costos de algunos insumos)</span>}
        </p>
      )}
      <ErrorText error={save.error} />
      <button type="submit" className="button wide" disabled={save.isPending}>{save.isPending ? "Guardando…" : "Guardar receta"}</button>
      {save.isSuccess && <p className="muted" role="status">Receta guardada.</p>}
    </form>
  );
}
