import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "../lib/api";
import { useDebounced, useToastOnError } from "../lib/hooks";
import { fc } from "../lib/format";
import { shrinkImage } from "../lib/image";
import { useToast } from "../ui/Toast";

// Website -> Products: choose which medicines are sold online. Opt-in on purpose: nothing from inventory is public until you list it.
interface Row { id: number; name: string; brand: string; category: string; pack_size: string; selling_price: number; stock_qty: number; is_listed: boolean; requires_prescription: boolean; image_url: string | null }
interface Res { total: number; page: number; page_size: number; categories: string[]; products: Row[] }

export default function WebsiteCatalogPane({ canEdit }: { canEdit: boolean }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("");
  const [listed, setListed] = useState("all");
  const [page, setPage] = useState(1);
  const dq = useDebounced(q);
  const key = ["website", "products", dq, category, listed, page];
  const res = useQuery({
    queryKey: key,
    queryFn: () => api.get<Res>(`/api/storefront/admin/products?q=${encodeURIComponent(dq)}&category=${encodeURIComponent(category)}&listed=${listed}&page=${page}`),
  });
  useToastOnError(res);
  const refresh = () => qc.invalidateQueries({ queryKey: ["website", "products"] });
  const one = useMutation({
    mutationFn: (v: { id: number; is_listed?: boolean; requires_prescription?: boolean }) =>
      api.put(`/api/storefront/admin/products/${v.id}`, { is_listed: v.is_listed, requires_prescription: v.requires_prescription }),
    onSuccess: () => { void refresh(); void qc.invalidateQueries({ queryKey: ["sf"] }); },
    onError: (e) => toast(errorMessage(e), "error"),
  });
  const bulk = useMutation({
    mutationFn: (is_listed: boolean) => api.post<{ changed: number }>("/api/storefront/admin/products/bulk", { is_listed, all_matching: true, q: dq, category }),
    onSuccess: (d) => { toast(`${d.changed} products updated.`, "success"); void refresh(); },
    onError: (e) => toast(errorMessage(e), "error"),
  });
  const [photoBusy, setPhotoBusy] = useState<number | null>(null);
  async function setPhoto(id: number, file: File | undefined) {
    if (!file) return;
    setPhotoBusy(id);
    try {
      const data = await shrinkImage(file, 800, 0.82);
      await api.post(`/api/storefront/admin/products/${id}/image`, { data_base64: data });
      await refresh();
      void qc.invalidateQueries({ queryKey: ["sf"] });
    } catch (e) { toast(errorMessage(e), "error"); } finally { setPhotoBusy(null); }
  }
  async function removePhoto(id: number) {
    try { await api.delete(`/api/storefront/admin/products/${id}/image`); await refresh(); void qc.invalidateQueries({ queryKey: ["sf"] }); } catch (e) { toast(errorMessage(e), "error"); }
  }
  const d = res.data;
  const pages = d ? Math.max(1, Math.ceil(d.total / d.page_size)) : 1;
  return (
    <div className="card card-body">
      <div className="alert alert-warning py-2 small">
        Only medicines you list here appear on your website. Do <strong>not</strong> list medicines you are not allowed to sell online (e.g. Schedule X / narcotics). Mark prescription medicines as <strong>Rx</strong>.
        Add a photo for each medicine (it is shrunk automatically). Customers see price and "In stock / Only a few left / Out of stock" only — never your purchase price or exact stock.
      </div>
      <div className="row g-2 mb-2">
        <div className="col-12 col-md-4"><input className="form-control" placeholder="Search medicine…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} /></div>
        <div className="col-6 col-md-3"><select className="form-select" value={category} onChange={(e) => { setCategory(e.target.value); setPage(1); }}><option value="">All categories</option>{d?.categories.map((c) => <option key={c}>{c}</option>)}</select></div>
        <div className="col-6 col-md-2"><select className="form-select" value={listed} onChange={(e) => { setListed(e.target.value); setPage(1); }}><option value="all">All</option><option value="yes">Listed</option><option value="no">Not listed</option></select></div>
        {canEdit && <div className="col-12 col-md-3 d-flex gap-1">
          <button type="button" className="btn btn-outline-success btn-sm" disabled={bulk.isPending || !d?.total} onClick={() => { if (window.confirm(`List all ${d?.total} matching products on the website?`)) bulk.mutate(true); }}>List all matching</button>
          <button type="button" className="btn btn-outline-secondary btn-sm" disabled={bulk.isPending || !d?.total} onClick={() => bulk.mutate(false)}>Unlist matching</button>
        </div>}
      </div>
      <div className="table-responsive"><table className="table table-sm align-middle">
        <thead><tr><th>Photo</th><th>Medicine</th><th>Category</th><th className="text-end">Price</th><th className="text-end">Stock</th><th>On website</th><th>Rx</th></tr></thead>
        <tbody>
          {d?.products.map((p) => (
            <tr key={p.id}>
              <td style={{ width: 90 }}>
                {p.image_url ? <img src={p.image_url} alt="" style={{ width: 44, height: 44, objectFit: "contain", borderRadius: 6, border: "1px solid #dee2e6" }} /> : <span className="text-muted small">—</span>}
                {canEdit && <div className="mt-1">
                  <label className="btn btn-outline-secondary btn-sm py-0 px-1 mb-0" style={{ fontSize: ".7rem" }}>{photoBusy === p.id ? "…" : p.image_url ? "Change" : "Add"}
                    <input type="file" accept="image/png,image/jpeg,image/webp" hidden disabled={photoBusy === p.id} onChange={(e) => { void setPhoto(p.id, e.target.files?.[0]); e.target.value = ""; }} /></label>
                  {p.image_url && <button type="button" className="btn btn-link btn-sm text-danger p-0 ms-1" style={{ fontSize: ".7rem" }} onClick={() => void removePhoto(p.id)}>remove</button>}
                </div>}
              </td>
              <td>{p.name}<div className="text-muted small">{[p.brand, p.pack_size].filter(Boolean).join(" · ")}</div></td>
              <td>{p.category}</td>
              <td className="text-end">{p.selling_price > 0 ? fc(p.selling_price) : <span className="text-danger small">no price</span>}</td>
              <td className="text-end">{p.stock_qty}</td>
              <td><input type="checkbox" className="form-check-input" checked={p.is_listed} disabled={!canEdit || p.selling_price <= 0} onChange={(e) => one.mutate({ id: p.id, is_listed: e.target.checked })} /></td>
              <td><input type="checkbox" className="form-check-input" checked={p.requires_prescription} disabled={!canEdit} onChange={(e) => one.mutate({ id: p.id, requires_prescription: e.target.checked })} /></td>
            </tr>))}
          {d && !d.products.length && <tr><td colSpan={7} className="text-muted text-center">No products found.</td></tr>}
        </tbody>
      </table></div>
      <div className="d-flex align-items-center gap-2">
        <button type="button" className="btn btn-sm btn-outline-secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>Prev</button>
        <span className="small text-muted">Page {page} of {pages} · {d?.total ?? 0} products</span>
        <button type="button" className="btn btn-sm btn-outline-secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</button>
      </div>
    </div>
  );
}
