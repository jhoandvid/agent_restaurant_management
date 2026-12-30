import { useEffect, useState } from "react";

export const MAX_QUANTITY = 50;
export type Cart = Record<number, number>;

function load(): Cart {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem("cart-v2") ?? "{}");
    return saved && typeof saved === "object" ? (saved as Cart) : {};
  } catch {
    return {};
  }
}

/** Producto → cantidad. Se conserva si el cliente recarga la página. */
export function useCart() {
  const [cart, setCart] = useState<Cart>(load);
  useEffect(() => localStorage.setItem("cart-v2", JSON.stringify(cart)), [cart]);

  const change = (id: number, delta: number) =>
    setCart(({ [id]: current = 0, ...rest }) => {
      const quantity = Math.min(current + delta, MAX_QUANTITY);
      return quantity > 0 ? { ...rest, [id]: quantity } : rest;
    });
  const remove = (ids: number[]) =>
    setCart((current) => Object.fromEntries(Object.entries(current).filter(([id]) => !ids.includes(Number(id)))));
  const clear = () => {
    // Se borra ya: al terminar el pedido la página cambia antes de que corra el efecto
    localStorage.removeItem("cart-v2");
    setCart({});
  };
  return { cart, change, remove, clear, replace: setCart };
}
