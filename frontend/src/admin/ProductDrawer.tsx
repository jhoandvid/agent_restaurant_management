import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { admin } from "../api";
import { Drawer, ErrorText, Photo } from "../components/ui";
import { SHOW_INVENTORY } from "../features";
import type { Product } from "../types";
import { RecipeEditor } from "./RecipeEditor";

export function ProductDrawer({ product, categories, onClose }: { product: Product | null; categories: string[]; onClose: () => void }) {
  const queryClient = useQueryClient();
  // Al crear: si falla la foto, reintentar actualiza este producto en vez de duplicarlo
  const [saved, setSaved] = useState(product);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["admin", "products"] });

  useEffect(() => {
    if (!file) return setPreview(null);
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  const save = useMutation({
    mutationFn: async (json: object) => {
      const result = saved
        ? await admin<Product>(`/products/${saved.id}`, { method: "PATCH", json })
        : await admin<Product>("/products", { method: "POST", json });
      setSaved(result);
      if (file) await admin(`/products/${result.id}/image`, { method: "PUT", body: file });
    },
    onSuccess: onClose,
    onSettled: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: number) => admin(`/products/${id}`, { method: "DELETE" }),
    onSuccess: onClose,
    onSettled: refresh,
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    save.mutate({
      name: data.get("name"),
      description: data.get("description"),
      price: Number(data.get("price")),
      category: data.get("category"),
      available: data.has("available"),
    });
  }

  const busy = save.isPending || remove.isPending;
  return (
    <Drawer title={product ? "Editar producto" : "Agregar producto"} onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <Photo product={{ name: "Foto del producto", image_url: preview ?? saved?.image_url ?? null }} />
        <label>
          Foto (JPG, PNG o WebP, máx. 5 MB)
          <input name="photo" type="file" accept="image/jpeg,image/png,image/webp" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </label>
        <label>Nombre<input name="name" required maxLength={80} defaultValue={product?.name} /></label>
        <label>Descripción<textarea name="description" rows={3} maxLength={300} defaultValue={product?.description} /></label>
        <label>Precio en pesos<input name="price" type="number" inputMode="numeric" required min={0} max={100_000_000} step={1} defaultValue={product?.price} /></label>
        <label>Categoría<input name="category" required maxLength={80} list="categories" defaultValue={product?.category} /></label>
        <datalist id="categories">{categories.map((c) => <option key={c} value={c} />)}</datalist>
        <label className="switch"><input name="available" type="checkbox" role="switch" defaultChecked={product?.available ?? true} /> Disponible en la carta</label>
        <ErrorText error={save.error ?? remove.error} />
        <button type="submit" className="button primary wide" disabled={busy}>{save.isPending ? "Guardando…" : "Guardar producto"}</button>
        {product && (
          <button
            type="button"
            className="button danger wide"
            disabled={busy}
            onClick={() => confirm(`¿Eliminar "${product.name}" de la carta? Los pedidos anteriores no cambian.`) && remove.mutate(product.id)}
          >
            Eliminar producto
          </button>
        )}
      </form>
      {SHOW_INVENTORY && (product ? <RecipeEditor product={product} /> : <p className="muted recipe-hint">Después de guardarlo, edítalo para agregar su receta.</p>)}
    </Drawer>
  );
}
