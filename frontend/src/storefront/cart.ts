import { useCallback, useEffect, useState } from "react";

export interface CartItem {
  product_id: number;
  name: string;
  quantity: number;
}
// Only ids + quantities are trusted by anything: the server re-prices every cart. Names are display-only.
const KEY = `sf_cart:${typeof window !== "undefined" ? window.location.hostname : ""}`;

function load(): CartItem[] {
  try {
    const raw = JSON.parse(window.localStorage.getItem(KEY) || "[]");
    if (!Array.isArray(raw)) return [];
    return raw
      .filter((x) => x && Number.isInteger(x.product_id) && Number.isInteger(x.quantity) && x.quantity > 0)
      .map((x) => ({ product_id: x.product_id, name: String(x.name || ""), quantity: Math.min(x.quantity, 50) }));
  } catch {
    return [];
  }
}

export function useCart(enabled: boolean) {
  const [items, setItems] = useState<CartItem[]>(() => (enabled ? load() : []));
  useEffect(() => {
    if (!enabled) return;
    try {
      window.localStorage.setItem(KEY, JSON.stringify(items));
    } catch {
      /* private mode: the cart simply lives in memory */
    }
  }, [items, enabled]);

  const add = useCallback((p: { product_id: number; name: string }, qty = 1) => {
    setItems((cur) => {
      const ex = cur.find((i) => i.product_id === p.product_id);
      if (ex) return cur.map((i) => (i === ex ? { ...i, quantity: Math.min(i.quantity + qty, 50) } : i));
      return [...cur, { product_id: p.product_id, name: p.name, quantity: Math.min(qty, 50) }];
    });
  }, []);
  const setQty = useCallback((id: number, qty: number) => {
    setItems((cur) => (qty <= 0 ? cur.filter((i) => i.product_id !== id) : cur.map((i) => (i.product_id === id ? { ...i, quantity: Math.min(qty, 50) } : i))));
  }, []);
  const clear = useCallback(() => setItems([]), []);
  const count = items.reduce((n, i) => n + i.quantity, 0);
  return { items, add, setQty, clear, count };
}
