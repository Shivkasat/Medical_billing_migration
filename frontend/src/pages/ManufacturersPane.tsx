import { useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { useDebounced, useToastOnError } from "../lib/hooks";
import type { Manufacturer } from "../lib/queries";
import ConfirmDeleteModal from "../ui/ConfirmDeleteModal";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";

// Config section, "Manufacturers" pill (NEW screen, no legacy page; pattern = StockistsPane). API: routers/manufacturers.py.
// Permissions: list = any logged-in user, + Add / import = inventory.add, Edit = inventory.edit, Delete = inventory.delete.
// The code is stored UPPER-case. Editing it is allowed, but it does NOT change products / old bills that carry the old code
// (plain strings, no FK) - the form says so. "Existing codes import karo" = POST /api/products/import-codes.
interface FormState {
  id: number | null; // null = Add
  oldCode: string;
  code: string;
  name: string;
  contact_person: string;
  mobile: string;
  gst_number: string;
  address: string;
  notes: string;
}

const EMPTY_FORM: FormState = { id: null, oldCode: "", code: "", name: "", contact_person: "", mobile: "", gst_number: "", address: "", notes: "" };

export default function ManufacturersPane() {
  const { can } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();

  const [input, setInput] = useState("");
  const [form, setForm] = useState<FormState | null>(null);
  const [saving, setSaving] = useState(false);
  const [importing, setImporting] = useState(false);
  const [del, setDel] = useState<{ id: number; name: string } | null>(null);
  const [deleting, setDeleting] = useState(false);

  const q = useDebounced(input.trim());
  const list = useQuery({
    queryKey: ["manufacturers", "list", q],
    queryFn: () => api.get<{ manufacturers: Manufacturer[] }>(q ? `/api/manufacturers?q=${encodeURIComponent(q)}` : "/api/manufacturers"),
    placeholderData: keepPreviousData,
  });
  useToastOnError(list);
  const rows = list.data?.manufacturers;

  function openEdit(m: Manufacturer) {
    setForm({
      id: m.id,
      oldCode: m.code,
      code: m.code,
      name: m.name || "",
      contact_person: m.contact_person || "",
      mobile: m.mobile || "",
      gst_number: m.gst_number || "",
      address: m.address || "",
      notes: m.notes || "",
    });
  }

  async function onSave() {
    if (!form) return;
    const code = form.code.trim().toUpperCase();
    const name = form.name.trim();
    if (!code) return void toast("Manufacturer code required.", "error");
    if (!name) return void toast("Manufacturer name required.", "error");
    const payload = {
      code,
      name,
      contact_person: form.contact_person.trim(),
      mobile: form.mobile.trim(),
      gst_number: form.gst_number.trim(),
      address: form.address.trim(),
      notes: form.notes.trim(),
    };
    setSaving(true);
    try {
      if (form.id !== null) {
        await api.put(`/api/manufacturers/${form.id}`, payload);
        toast("Manufacturer updated.");
      } else {
        await api.post("/api/manufacturers", payload);
        toast("Manufacturer added.");
      }
      setForm(null);
      await queryClient.invalidateQueries({ queryKey: ["manufacturers"] });
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setSaving(false);
    }
  }

  async function onConfirmDelete() {
    if (!del) return;
    setDeleting(true);
    try {
      await api.delete(`/api/manufacturers/${del.id}`);
      toast("Manufacturer deleted.");
      setDel(null);
      await queryClient.invalidateQueries({ queryKey: ["manufacturers"] });
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setDeleting(false);
    }
  }

  async function onImport() {
    setImporting(true);
    try {
      const r = await api.post<{ created: number; skipped: number; codes: string[] }>("/api/products/import-codes", {});
      toast(
        r.created
          ? `${r.created} naye code jude (${r.codes.join(", ")}); ${r.skipped} pehle se the.`
          : `Koi naya code nahi mila (${r.skipped} pehle se hain).`,
      );
      await queryClient.invalidateQueries({ queryKey: ["manufacturers"] });
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setImporting(false);
    }
  }

  const set = (k: keyof FormState) => (e: { target: { value: string } }) => setForm((f) => (f ? { ...f, [k]: e.target.value } : f));
  const codeChanged = form !== null && form.id !== null && form.code.trim().toUpperCase() !== form.oldCode;

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-center">
          <div className="col-12 col-md-4">
            <h6 className="fw-bold mb-0">
              Manufacturers <span className="text-muted fw-normal">{rows ? `${rows.length} manufacturer(s)` : ""}</span>
            </h6>
          </div>
          <div className="col-12 col-md-4">
            <input className="form-control" placeholder="Search code, name…" value={input} onChange={(e) => setInput(e.target.value)} />
          </div>
          <div className="col-12 col-md-4 d-flex gap-2 justify-content-md-end">
            {can("inventory.add") && (
              <>
                <button type="button" className="btn btn-outline-secondary" onClick={onImport} disabled={importing}>
                  Existing codes import karo
                </button>
                <button type="button" className="btn btn-brand" onClick={() => setForm({ ...EMPTY_FORM })}>
                  + Add
                </button>
              </>
            )}
          </div>
        </div>
      </div>

      <div className="card-s p-3">
        <div className="table-responsive">
          <table className="table table-hover align-middle mb-0">
            <thead>
              <tr>
                <th>Code</th>
                <th>Name</th>
                <th>Contact</th>
                <th>Mobile</th>
                <th>GST No.</th>
                <th className="text-center">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows?.map((m) => (
                <tr key={m.id}>
                  <td className="fw-semibold">{m.code}</td>
                  <td>{m.name}</td>
                  <td>{m.contact_person || "-"}</td>
                  <td>{m.mobile || "-"}</td>
                  <td>
                    <small>{m.gst_number || "-"}</small>
                  </td>
                  <td className="text-center">
                    {can("inventory.edit") && (
                      <button type="button" className="btn btn-sm btn-outline-primary me-1" title="Edit" onClick={() => openEdit(m)}>
                        Edit
                      </button>
                    )}
                    {can("inventory.delete") && (
                      <button type="button" className="btn btn-sm btn-outline-danger" title="Delete" onClick={() => setDel({ id: m.id, name: m.code })}>
                        Delete
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {rows && rows.length === 0 && <div className="text-muted text-center py-4">No manufacturers yet. "Existing codes import karo" se products / bills ke codes le aao.</div>}
      </div>

      {form && (
        <Modal
          title={form.id !== null ? "Edit Manufacturer" : "Add Manufacturer"}
          onClose={() => setForm(null)}
          footer={
            <>
              <button type="button" className="btn btn-secondary" onClick={() => setForm(null)}>
                Cancel
              </button>
              <button type="button" className="btn btn-brand" onClick={onSave} disabled={saving}>
                Save
              </button>
            </>
          }
        >
          <div className="modal-body">
            <form onSubmit={(e) => e.preventDefault()}>
              <div className="row g-2 mb-2">
                <Field id="mfgCode" label="Code *" wrap="col-4" value={form.code} onChange={set("code")} />
                <Field id="mfgName" label="Name *" wrap="col-8" value={form.name} onChange={set("name")} />
              </div>
              {codeChanged && (
                <div className="alert alert-warning py-2 small">
                  Code badalne se purane products / bills ka mfg code nahi badlega — wo purane code ke saath hi rahenge.
                </div>
              )}
              <div className="row g-2 mb-2">
                <Field id="mfgContact" label="Contact Person" wrap="col-6" value={form.contact_person} onChange={set("contact_person")} />
                <Field id="mfgMobile" label="Mobile" wrap="col-6" value={form.mobile} onChange={set("mobile")} />
              </div>
              <Field id="mfgGst" label="GST Number" wrap="mb-2" value={form.gst_number} onChange={set("gst_number")} />
              <Field id="mfgAddress" label="Address" wrap="mb-2" as="textarea" rows={2} value={form.address} onChange={set("address")} />
              <Field id="mfgNotes" label="Notes" wrap="mb-2" value={form.notes} onChange={set("notes")} />
            </form>
          </div>
        </Modal>
      )}

      {del && <ConfirmDeleteModal name={del.name} busy={deleting} onConfirm={onConfirmDelete} onClose={() => setDel(null)} />}
    </>
  );
}
