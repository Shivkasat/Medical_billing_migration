import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { useCategories } from "../lib/queries";
import { useToast } from "./Toast";

/** Searchable category dropdown (optional field). Pick from Config -> Categories, or type to filter; if the name is new and the user may
 *  add categories, "+ Add 'xyz'" creates it. "No category" clears the field. The value stays plain text (products.category). */
export default function CategoryPicker({ id, value, onChange }: { id?: string; value: string; onChange: (v: string) => void }) {
  const { can } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const cats = useCategories();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const canCreate = can("settings.edit") || can("inventory.add") || can("inventory.edit");

  useEffect(() => {
    if (!open) return;
    const h = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) { setOpen(false); setQ(""); } };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, [open]);

  const names = cats.data?.categories.map((c) => c.name) ?? [];
  const term = q.trim().toLowerCase();
  const shown = useMemo(() => names.filter((n) => !term || n.toLowerCase().includes(term)).slice(0, 80), [names, term]);
  const exact = names.some((n) => n.toLowerCase() === term);

  function pick(v: string) { onChange(v); setOpen(false); setQ(""); }
  async function add() {
    const name = q.trim();
    if (!name || busy) return;
    setBusy(true);
    try {
      const r = await api.post<{ category: { name: string } }>("/api/categories", { name });
      await qc.invalidateQueries({ queryKey: ["categories"] });
      pick(r.category.name);
    } catch (e) { toast(errorMessage(e), "error"); } finally { setBusy(false); }
  }

  return (
    <div className="position-relative" ref={box}>
      <input id={id} className="form-control" placeholder="No category (optional)" autoComplete="off"
        value={open ? q : value} onFocus={() => { setOpen(true); setQ(""); }} onChange={(e) => { setOpen(true); setQ(e.target.value); }} />
      {open && (
        <div className="list-group position-absolute w-100 shadow" style={{ zIndex: 1055, maxHeight: 220, overflowY: "auto" }}>
          <button type="button" className="list-group-item list-group-item-action text-muted" onClick={() => pick("")}>— No category —</button>
          {shown.map((n) => (
            <button key={n} type="button" className={`list-group-item list-group-item-action${n === value ? " active" : ""}`} onClick={() => pick(n)}>{n}</button>
          ))}
          {!shown.length && !term && <div className="list-group-item text-muted small">No categories yet. Add them in Config → Categories.</div>}
          {term && !exact && canCreate && (
            <button type="button" className="list-group-item list-group-item-action text-primary" disabled={busy} onClick={() => void add()}>+ Add “{q.trim()}” as new category</button>
          )}
          {term && !shown.length && !canCreate && <div className="list-group-item text-muted small">No match.</div>}
        </div>
      )}
    </div>
  );
}
