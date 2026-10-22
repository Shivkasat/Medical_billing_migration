import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { shrinkImage } from "../lib/image";
import { useToast } from "../ui/Toast";

// Website -> Categories: every category that exists (Config list + names medicines already use) with the picture the website shows
// on its category tile. No picture = the first photo of a medicine in that category (or a coloured letter).
interface Row { id: number | null; name: string; count: number; image_url: string | null; show_on_website: boolean }

export default function WebsiteCategoriesPane({ canEdit }: { canEdit: boolean }) {
  const toast = useToast();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["website", "categories"], queryFn: () => api.get<{ categories: Row[] }>("/api/storefront/admin/categories") });
  useToastOnError(q);
  const [busy, setBusy] = useState<string | null>(null);
  const done = async () => { await qc.invalidateQueries({ queryKey: ["website", "categories"] }); void qc.invalidateQueries({ queryKey: ["categories"] }); void qc.invalidateQueries({ queryKey: ["sf"] }); };

  async function setImage(name: string, file: File | undefined) {
    if (!file) return;
    setBusy(name);
    try {
      const data = await shrinkImage(file, 400, 0.85);
      await api.put("/api/storefront/admin/categories/image", { name, data_base64: data });
      await done();
    } catch (e) { toast(errorMessage(e), "error"); } finally { setBusy(null); }
  }
  async function setShow(name: string, show: boolean) {
    setBusy(name);
    try { await api.put("/api/storefront/admin/categories/visibility", { name, show }); await done(); } catch (e) { toast(errorMessage(e), "error"); } finally { setBusy(null); }
  }
  async function removeImage(name: string) {
    setBusy(name);
    try { await api.put("/api/storefront/admin/categories/image", { name, data_base64: null }); await done(); } catch (e) { toast(errorMessage(e), "error"); } finally { setBusy(null); }
  }

  return (
    <div className="card card-body">
      <div className="text-muted small mb-2">Add a picture for each category. It appears on the round category tiles of your home page. Untick “On website” to hide a category from the website menu, tiles and shelves (its medicines are not removed). New categories are added in Config → Categories.</div>
      <div className="table-responsive"><table className="table table-sm align-middle">
        <thead><tr><th style={{ width: 90 }}>Picture</th><th>Category</th><th className="text-end">Medicines</th><th>On website</th><th /></tr></thead>
        <tbody>
          {q.data?.categories.map((c) => (
            <tr key={c.name} className={c.show_on_website ? "" : "text-muted"}>
              <td>{c.image_url ? <img src={c.image_url} alt="" style={{ width: 56, height: 56, objectFit: "cover", borderRadius: "50%", border: "1px solid #dee2e6" }} />
                : <div className="d-flex align-items-center justify-content-center bg-light text-muted" style={{ width: 56, height: 56, borderRadius: "50%", border: "1px dashed #ced4da" }}>{(c.name[0] || "?").toUpperCase()}</div>}</td>
              <td>{c.name}</td>
              <td className="text-end">{c.count}</td>
              <td><input type="checkbox" className="form-check-input" checked={c.show_on_website} disabled={!canEdit || busy !== null} onChange={(e) => void setShow(c.name, e.target.checked)} aria-label={`Show ${c.name} on website`} />{!c.show_on_website && <span className="small ms-2">hidden</span>}</td>
              <td className="text-end">{canEdit && <>
                <label className={`btn btn-outline-primary btn-sm mb-0${busy === c.name ? " disabled" : ""}`}>{busy === c.name ? "Uploading…" : c.image_url ? "Change" : "Upload picture"}
                  <input type="file" accept="image/png,image/jpeg,image/webp" hidden disabled={busy !== null} onChange={(e) => { void setImage(c.name, e.target.files?.[0]); e.target.value = ""; }} /></label>
                {c.image_url && <button type="button" className="btn btn-link btn-sm text-danger" disabled={busy !== null} onClick={() => void removeImage(c.name)}>remove</button>}
              </>}</td>
            </tr>))}
          {q.data && !q.data.categories.length && <tr><td colSpan={5} className="text-center text-muted">No categories yet. Add some in Config → Categories (or set a category on your medicines).</td></tr>}
        </tbody>
      </table></div>
    </div>
  );
}
