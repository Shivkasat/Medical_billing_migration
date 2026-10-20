import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { useToast } from "../ui/Toast";

// Website -> Offers. Percent = % off the line; Amount = ₹ off PER UNIT. Offers never stack (best one per product). Re-checked on the server at order time.
interface Offer { id: number; title: string; description: string; discount_type: "percent" | "amount"; discount_value: string; applies_to: "all" | "products" | "categories"; product_ids: number[]; categories: string[]; starts_on: string | null; ends_on: string | null; is_active: boolean; is_live_now: boolean }
interface Draft { id: number | null; title: string; description: string; discount_type: "percent" | "amount"; discount_value: string; applies_to: "all" | "products" | "categories"; categories: string; product_ids: string; starts_on: string; ends_on: string; is_active: boolean }
const EMPTY: Draft = { id: null, title: "", description: "", discount_type: "percent", discount_value: "10", applies_to: "all", categories: "", product_ids: "", starts_on: "", ends_on: "", is_active: true };

export default function WebsiteOffersPane({ canEdit }: { canEdit: boolean }) {
  const toast = useToast();
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["website", "offers"], queryFn: () => api.get<{ offers: Offer[] }>("/api/storefront/admin/offers") });
  useToastOnError(list);
  const [d, setD] = useState<Draft | null>(null);
  const done = () => { setD(null); void qc.invalidateQueries({ queryKey: ["website", "offers"] }); void qc.invalidateQueries({ queryKey: ["sf"] }); };
  const save = useMutation({
    mutationFn: (x: Draft) => {
      const body = {
        title: x.title, description: x.description, discount_type: x.discount_type, discount_value: x.discount_value, applies_to: x.applies_to,
        categories: x.categories.split(",").map((s) => s.trim()).filter(Boolean),
        product_ids: x.product_ids.split(",").map((s) => parseInt(s.trim(), 10)).filter((n) => Number.isInteger(n)),
        starts_on: x.starts_on || null, ends_on: x.ends_on || null, is_active: x.is_active,
      };
      return x.id ? api.put(`/api/storefront/admin/offers/${x.id}`, body) : api.post("/api/storefront/admin/offers", body);
    },
    onSuccess: () => { toast("Offer saved.", "success"); done(); },
    onError: (e) => toast(errorMessage(e), "error"),
  });
  const del = useMutation({ mutationFn: (id: number) => api.delete(`/api/storefront/admin/offers/${id}`), onSuccess: () => { toast("Offer deleted.", "success"); done(); }, onError: (e) => toast(errorMessage(e), "error") });
  const edit = (o: Offer) => setD({ id: o.id, title: o.title, description: o.description, discount_type: o.discount_type, discount_value: o.discount_value, applies_to: o.applies_to, categories: o.categories.join(", "), product_ids: o.product_ids.join(", "), starts_on: o.starts_on ?? "", ends_on: o.ends_on ?? "", is_active: o.is_active });
  const up = (patch: Partial<Draft>) => setD((cur) => (cur ? { ...cur, ...patch } : cur));
  return (
    <div className="card card-body">
      <div className="d-flex align-items-center mb-2"><h6 className="mb-0">Offers</h6>{canEdit && <button type="button" className="btn btn-sm btn-primary ms-auto" onClick={() => setD(EMPTY)}>New offer</button>}</div>
      <div className="table-responsive"><table className="table table-sm align-middle">
        <thead><tr><th>Title</th><th>Discount</th><th>Applies to</th><th>Dates</th><th>Status</th><th /></tr></thead>
        <tbody>
          {list.data?.offers.map((o) => (
            <tr key={o.id}>
              <td>{o.title}</td>
              <td>{o.discount_type === "percent" ? `${Number(o.discount_value)}%` : `₹${Number(o.discount_value)} / unit`}</td>
              <td>{o.applies_to === "all" ? "All listed products" : o.applies_to === "categories" ? o.categories.join(", ") : `${o.product_ids.length} product(s)`}</td>
              <td className="small">{o.starts_on ?? "—"} → {o.ends_on ?? "—"}</td>
              <td><span className={`badge text-bg-${o.is_live_now ? "success" : "secondary"}`}>{o.is_live_now ? "Live" : o.is_active ? "Scheduled / expired" : "Inactive"}</span></td>
              <td className="text-end">{canEdit && <><button type="button" className="btn btn-sm btn-outline-secondary me-1" onClick={() => edit(o)}>Edit</button><button type="button" className="btn btn-sm btn-outline-danger" onClick={() => { if (window.confirm("Delete this offer?")) del.mutate(o.id); }}>Delete</button></>}</td>
            </tr>))}
          {list.data && !list.data.offers.length && <tr><td colSpan={6} className="text-muted text-center">No offers yet.</td></tr>}
        </tbody>
      </table></div>
      {d && (
        <div className="border rounded p-3 mt-2">
          <div className="row g-2">
            <div className="col-12 col-md-6"><label className="form-label mb-1">Title</label><input className="form-control" maxLength={120} value={d.title} onChange={(e) => up({ title: e.target.value })} /></div>
            <div className="col-6 col-md-3"><label className="form-label mb-1">Type</label><select className="form-select" value={d.discount_type} onChange={(e) => up({ discount_type: e.target.value as Draft["discount_type"] })}><option value="percent">Percent off</option><option value="amount">₹ off per unit</option></select></div>
            <div className="col-6 col-md-3"><label className="form-label mb-1">Value</label><input className="form-control" type="number" min="0" step="0.01" value={d.discount_value} onChange={(e) => up({ discount_value: e.target.value })} /></div>
            <div className="col-12"><label className="form-label mb-1">Description</label><input className="form-control" maxLength={500} value={d.description} onChange={(e) => up({ description: e.target.value })} /></div>
            <div className="col-12 col-md-4"><label className="form-label mb-1">Applies to</label><select className="form-select" value={d.applies_to} onChange={(e) => up({ applies_to: e.target.value as Draft["applies_to"] })}><option value="all">All listed products</option><option value="categories">Categories</option><option value="products">Specific products</option></select></div>
            {d.applies_to === "categories" && <div className="col-12 col-md-8"><label className="form-label mb-1">Categories (comma separated)</label><input className="form-control" value={d.categories} onChange={(e) => up({ categories: e.target.value })} /></div>}
            {d.applies_to === "products" && <div className="col-12 col-md-8"><label className="form-label mb-1">Product IDs (comma separated — see ID in Inventory)</label><input className="form-control" value={d.product_ids} onChange={(e) => up({ product_ids: e.target.value })} /></div>}
            <div className="col-6 col-md-3"><label className="form-label mb-1">Starts</label><input className="form-control" type="date" value={d.starts_on} onChange={(e) => up({ starts_on: e.target.value })} /></div>
            <div className="col-6 col-md-3"><label className="form-label mb-1">Ends</label><input className="form-control" type="date" value={d.ends_on} onChange={(e) => up({ ends_on: e.target.value })} /></div>
            <div className="col-12 col-md-3 d-flex align-items-end"><label><input type="checkbox" className="form-check-input me-1" checked={d.is_active} onChange={(e) => up({ is_active: e.target.checked })} />Active</label></div>
          </div>
          <div className="mt-2 d-flex gap-2"><button type="button" className="btn btn-primary btn-sm" disabled={save.isPending || !d.title.trim()} onClick={() => save.mutate(d)}>Save offer</button><button type="button" className="btn btn-outline-secondary btn-sm" onClick={() => setD(null)}>Cancel</button></div>
        </div>
      )}
    </div>
  );
}
