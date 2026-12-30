import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Minus, Plus, ShoppingBag } from "lucide-react";
import { useRef, useState } from "react";
import { Link } from "react-router";
import { api, useStore } from "../api";
import { ErrorText, Photo } from "../components/ui";
import { money } from "../format";
import type { Product } from "../types";
import { CartDrawer } from "./CartDrawer";
import { ChatWidget, useSession } from "./ChatWidget";
import { useMyOrders } from "./MyOrdersPage";
import { finished } from "./TrackingPage";
import { MAX_QUANTITY, useCart } from "./useCart";

export function Quantity({ product, quantity, onChange }: { product: Pick<Product, "name">; quantity: number; onChange: (delta: number) => void }) {
  const add = useRef<HTMLButtonElement>(null);
  return (
    <div className={quantity ? "stepper" : ""}>
      {quantity > 0 && (
        <>
          <button
            type="button"
            aria-label={`Quitar ${product.name}`}
            onClick={() => {
              if (quantity === 1) add.current?.focus(); // este botón va a desaparecer
              onChange(-1);
            }}
          >
            <Minus size={18} />
          </button>
          <span aria-live="polite">{quantity}</span>
        </>
      )}
      <button
        ref={add}
        key="add"
        type="button"
        className={quantity ? "" : "button primary"}
        aria-label={`Agregar ${product.name}`}
        disabled={quantity >= MAX_QUANTITY}
        onClick={() => onChange(1)}
      >
        {quantity ? <Plus size={18} /> : "Agregar"}
      </button>
    </div>
  );
}

export function StorePage() {
  const { data: store } = useStore();
  const name = store?.name ?? "";
  const { data: session } = useSession();
  const { data: products = [], error, isPending } = useQuery({
    queryKey: ["products"],
    queryFn: () => api<Product[]>("/products"),
  });
  const { cart, change, remove, clear, replace } = useCart();
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const { data: orders = [] } = useMyOrders();
  const pending = orders.filter((o) => !finished(o.status)).length;

  const categories = [...new Set(products.map((p) => p.category))];
  const category = selected && categories.includes(selected) ? selected : null;
  const lines = products.filter((p) => cart[p.id]).map((product) => ({ product, quantity: cart[product.id] }));
  const count = lines.reduce((sum, l) => sum + l.quantity, 0);
  const total = lines.reduce((sum, l) => sum + l.quantity * l.product.price, 0);

  return (
    <div className="store">
      <title>{name ? `${name} · Carta` : "Carta"}</title>
      <header className="store-head">
        <h1>{name}</h1>
        <button type="button" className="button primary" onClick={() => setOpen(true)}>
          <ShoppingBag size={18} /> Pedido <span className="count">{count}</span>
        </button>
      </header>
      <main>
        {orders.length > 0 && (
          <Link className="last-order" to="/pedidos">
            {pending ? `Tienes ${pending} ${pending === 1 ? "pedido" : "pedidos"} en curso` : "Ver mis pedidos"} <ArrowRight size={18} />
          </Link>
        )}
        {categories.length > 0 && (
          <nav className="chips" aria-label="Categorías">
            {[null, ...categories].map((c) => (
              <button key={c ?? ""} type="button" aria-pressed={c === category} onClick={() => setSelected(c)}>
                {c ?? "Todo"}
              </button>
            ))}
          </nav>
        )}
        <ErrorText error={error} />
        {isPending && (
          <div className="menu-grid" role="status" aria-label="Cargando la carta">
            {Array.from({ length: 8 }, (_, i) => <div key={i} className="photo skeleton" />)}
          </div>
        )}
        {!isPending && !error && !products.length && <p className="muted">Todavía no hay productos en la carta.</p>}
        {categories.filter((c) => !category || c === category).map((c) => (
          <section key={c} className="menu-section">
            <h2>{c}</h2>
            <div className="menu-grid">
              {products.filter((p) => p.category === c).map((product) => (
                <article key={product.id} className="dish">
                  <Photo product={product} />
                  <h3>{product.name}</h3>
                  <p className="muted">{product.description}</p>
                  <div className="dish-foot">
                    <strong>{money(product.price)}</strong>
                    <Quantity product={product} quantity={cart[product.id] ?? 0} onChange={(d) => change(product.id, d)} />
                  </div>
                </article>
              ))}
            </div>
          </section>
        ))}
        <footer className="store-foot muted">
          <p>Pregunta por ingredientes y alérgenos antes de ordenar. Las fotos son ilustrativas.</p>
        </footer>
      </main>
      {count > 0 && (
        <button type="button" className="button primary mobile-cart" onClick={() => setOpen(true)}>
          <span>Ver pedido ({count})</span><strong>{money(total)}</strong>
        </button>
      )}
      {store?.chat && !open && <ChatWidget cart={cart} count={count} total={total} change={change} replaceCart={replace} />}
      {open && <CartDrawer profile={session?.profile} lines={lines} total={total} change={change} remove={remove} clear={clear} onClose={() => setOpen(false)} />}
    </div>
  );
}
