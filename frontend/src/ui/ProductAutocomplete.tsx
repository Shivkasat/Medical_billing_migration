import { useEffect, useRef, useState } from "react";
import { fc } from "../lib/format";
import type { Product } from "../lib/queries";

// Port of the legacy setupAutocomplete() (index.html L1070-L1115) for the Purchases form: type to search name /
// brand / barcode / IMEI (max 12), ArrowUp / ArrowDown / Enter / Escape, click to pick, click outside closes.
// Difference: typing again after a pick clears the picked product (legacy kept the old hidden id).
export default function ProductAutocomplete({
  products,
  text,
  onText,
  onPick,
}: {
  products: readonly Product[];
  text: string;
  onText: (t: string) => void;
  onPick: (p: Product | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const wrap = useRef<HTMLDivElement>(null);

  const q = text.trim().toLowerCase();
  const matches = q
    ? products
        .filter(
          (p) =>
            p.name.toLowerCase().includes(q) ||
            (p.brand || "").toLowerCase().includes(q) ||
            (p.shelf_location || "").toLowerCase().includes(q) ||
            (p.barcode || "").toLowerCase().includes(q) ||
            (p.imei || "").toLowerCase().includes(q),
        )
        .slice(0, 12)
    : [];

  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (wrap.current && !wrap.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("click", onDoc);
    return () => document.removeEventListener("click", onDoc);
  }, []);

  function pick(p: Product) {
    onText(p.name);
    onPick(p);
    setOpen(false);
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => Math.min(i + 1, matches.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (open && matches[active]) pick(matches[active]);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  }

  return (
    <div className="ac-wrap" ref={wrap}>
      <input
        className="form-control"
        placeholder="Type product…"
        autoComplete="off"
        value={text}
        onChange={(e) => {
          onText(e.target.value);
          onPick(null);
          setActive(0);
          setOpen(true);
        }}
        onKeyDown={onKeyDown}
      />
      {open && matches.length > 0 && (
        <div className="ac-list">
          {matches.map((p, i) => (
            <div key={p.id} className={`ac-item${i === active ? " active" : ""}`} onClick={() => pick(p)}>
              <strong>{p.name}</strong>{" "}
              <small>
                {p.brand || ""} · Stock:{p.stock_qty} · {fc(p.selling_price)}
              </small>
              {p.shelf_location && <small className="ms-2 text-muted">{p.shelf_location}</small>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
