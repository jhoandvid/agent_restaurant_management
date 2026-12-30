import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Search } from "lucide-react";
import { useState } from "react";
import { admin } from "../api";
import { ErrorText, Photo } from "../components/ui";
import { money } from "../format";
import type { Product } from "../types";
import { PageTitle } from "./AdminLayout";
import { ProductDrawer } from "./ProductDrawer";

export function ProductsPage() {
  const queryClient = useQueryClient();
  const [text, setText] = useState("");
  const [editing, setEditing] = useState<Product | "new" | null>(null);
  const { data: products = [], error, isPending } = useQuery({
    queryKey: ["admin", "products"],
    queryFn: () => admin<Product[]>("/products"),
  });
  const toggle = useMutation({
    mutationFn: (product: Product) => admin(`/products/${product.id}`, { method: "PATCH", json: { available: !product.available } }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin", "products"] }),
  });
  const query = text.trim().toLowerCase();
  const shown = products.filter((p) => `${p.name} ${p.category}`.toLowerCase().includes(query));

  return (
    <>
      <PageTitle>Productos</PageTitle>
      <div className="page-head">
        <h1>Productos</h1>
        <button type="button" className="button primary" onClick={() => setEditing("new")}><Plus size={18} /> Agregar producto</button>
      </div>
      <div className="toolbar">
        <div className="search">
          <Search size={18} aria-hidden />
          <input type="search" aria-label="Buscar productos" placeholder="Nombre o categoría" value={text} onChange={(e) => setText(e.target.value)} />
        </div>
      </div>
      <ErrorText error={error ?? toggle.error} />
      {isPending && <div className="panel-box skeleton table-skeleton" role="status" aria-label="Cargando productos" />}
      {!isPending && !error && !shown.length && (
        <div className="panel-box empty-state"><p>{products.length ? "Ningún producto coincide con la búsqueda." : "La carta está vacía. Agrega tu primer producto."}</p></div>
      )}
      <div className="product-grid">
        {shown.map((product) => (
          <article key={product.id} className={`panel-box product-card ${product.available ? "" : "off"}`}>
            <Photo product={product} />
            <div className="product-info">
              <h2>{product.name}</h2>
              <p className="muted">{product.category}</p>
              <strong>{money(product.price)}</strong>
            </div>
            <div className="product-actions">
              <label className="switch">
                <input
                  type="checkbox"
                  role="switch"
                  checked={product.available}
                  aria-label={`${product.name} disponible`}
                  disabled={toggle.isPending && toggle.variables.id === product.id}
                  onChange={() => toggle.mutate(product)}
                />
                {product.available ? "Disponible" : "Agotado"}
              </label>
              <button type="button" className="button small" aria-label={`Editar ${product.name}`} onClick={() => setEditing(product)}>Editar</button>
            </div>
          </article>
        ))}
      </div>
      {editing && (
        <ProductDrawer product={editing === "new" ? null : editing} categories={[...new Set(products.map((p) => p.category))]} onClose={() => setEditing(null)} />
      )}
    </>
  );
}
