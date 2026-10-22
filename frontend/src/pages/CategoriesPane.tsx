import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { useCategories } from "../lib/queries";
import { useToast } from "./../ui/Toast";

// Config -> Categories: the shop's category list (used by the searchable dropdown on the medicine form and by the website).
// "from medicines" = a category name that medicines already use but that is not in the list yet: one click adds it.
export default function CategoriesPane() {
  const { can } = useAuth();
  const canEdit = can("settings.edit");
  const toast = useToast();
  const qc = useQueryClient();
  const cats = useCategories();
  useToastOnError(cats);
  const [name, setName] = useState("");
  const [edit, setEdit] = useState<{ id: number; name: string } | null>(null);
  const refresh = () => { void qc.invalidateQueries({ queryKey: ["categories"] }); void qc.invalidateQueries({ queryKey: ["products"] }); void qc.invalidateQueries({ queryKey: ["website"] }); void qc.invalidateQueries({ queryKey: ["sf"] }); };
  const fail = (e: unknown) => toast(errorMessage(e), "error");
  const add = useMutation({ mutationFn: (n: string) => api.post("/api/categories", { name: n }), onSuccess: () => { setName(""); refresh(); }, onError: fail });
  const rename = useMutation({ mutationFn: (v: { id: number; name: string }) => api.put(`/api/categories/${v.id}`, { name: v.name }), onSuccess: () => { setEdit(null); toast("Category renamed.", "success"); refresh(); }, onError: fail });
  const del = useMutation({ mutationFn: (id: number) => api.delete(`/api/categories/${id}`), onSuccess: () => { toast("Category deleted.", "success"); refresh(); }, onError: fail });

  return (
    <div className="card card-body">
      <h5 className="mb-1">Categories</h5>
      <div className="text-muted small mb-3">Used in the Category dropdown of every medicine, and for the category pictures on your website.</div>
      {canEdit && (
        <form className="input-group mb-3" style={{ maxWidth: 460 }} onSubmit={(e) => { e.preventDefault(); if (name.trim()) add.mutate(name.trim()); }}>
          <input className="form-control" placeholder="New category (e.g. Fever & Pain)" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
          <button type="submit" className="btn btn-brand" disabled={!name.trim() || add.isPending}>Add</button>
        </form>
      )}
      <div className="table-responsive"><table className="table table-sm align-middle">
        <thead><tr><th>Category</th><th className="text-end">Medicines</th><th /></tr></thead>
        <tbody>
          {cats.data?.categories.map((c) => (
            <tr key={c.name}>
              <td>
                {edit && edit.id === c.id
                  ? <input className="form-control form-control-sm" style={{ maxWidth: 300 }} autoFocus value={edit.name} onChange={(e) => setEdit({ id: edit.id, name: e.target.value })} />
                  : <>{c.name}{c.id === null && <span className="badge text-bg-light border ms-2">from medicines</span>}</>}
              </td>
              <td className="text-end">{c.count}</td>
              <td className="text-end">
                {canEdit && c.id !== null && (edit && edit.id === c.id
                  ? <><button type="button" className="btn btn-sm btn-brand me-1" disabled={rename.isPending || !edit.name.trim()} onClick={() => rename.mutate({ id: c.id!, name: edit.name })}>Save</button>
                      <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => setEdit(null)}>Cancel</button></>
                  : <><button type="button" className="btn btn-sm btn-outline-secondary me-1" onClick={() => setEdit({ id: c.id!, name: c.name })}>Rename</button>
                      <button type="button" className="btn btn-sm btn-outline-danger" disabled={c.count > 0} title={c.count > 0 ? "Medicines use this category" : ""} onClick={() => { if (window.confirm(`Delete category “${c.name}”?`)) del.mutate(c.id!); }}>Delete</button></>)}
                {canEdit && c.id === null && <button type="button" className="btn btn-sm btn-outline-primary" onClick={() => add.mutate(c.name)}>Add to list</button>}
              </td>
            </tr>))}
          {cats.data && !cats.data.categories.length && <tr><td colSpan={3} className="text-center text-muted">No categories yet.</td></tr>}
        </tbody>
      </table></div>
    </div>
  );
}
