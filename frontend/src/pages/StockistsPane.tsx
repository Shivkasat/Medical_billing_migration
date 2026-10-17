import { useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import type { Supplier } from "../lib/queries";
import { useDebounced, useToastOnError } from "../lib/hooks";
import ConfirmDeleteModal from "../ui/ConfirmDeleteModal";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";

// Config section (Phase 2): this is the old SuppliersPage, now the "Stockists" pill of ConfigPage - same API (/api/suppliers),
// same query keys, same behaviour. Port of the legacy Suppliers tab (templates/client/index.html): tab markup L374-L393, #supplierModal L541-L565,
// #deleteModal L566-L579; JS loadSuppliers L1841, search debounce L1859-L1860, openEditSupplier L1869,
// save L1885-L1898 (PUT / POST), confirmDelete L1047 + btnConfirmDelete L1052-L1059 (supplier branch).
// Differences: the legacy icons (Bootstrap Icons, not bundled) are text labels — "+ Add", "Edit", "Delete".
interface ListResponse {
  suppliers: Supplier[];
}
interface OneResponse {
  supplier: Supplier;
}

interface FormState {
  id: number | null; // null = Add, number = Edit (legacy hidden #supplierId)
  agency_name: string;
  contact_person: string;
  mobile: string;
  gst_number: string;
  address: string;
  notes: string;
}

const EMPTY_FORM: FormState = { id: null, agency_name: "", contact_person: "", mobile: "", gst_number: "", address: "", notes: "" };

export default function StockistsPane() {
  const { can } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();

  const [input, setInput] = useState("");
  const [form, setForm] = useState<FormState | null>(null);
  const [saving, setSaving] = useState(false);
  const [del, setDel] = useState<{ id: number; name: string } | null>(null);
  const [deleting, setDeleting] = useState(false);


  // Legacy: the search box reloads the list 280 ms after the last keystroke (L1860).
  const q = useDebounced(input.trim());
  const list = useQuery({
    queryKey: ["suppliers", "list", q],
    queryFn: () => api.get<ListResponse>(q ? `/api/suppliers?q=${encodeURIComponent(q)}` : "/api/suppliers"),
    placeholderData: keepPreviousData,
  });
  useToastOnError(list);

  const suppliers = list.data?.suppliers;

  async function openEdit(id: number) {
    try {
      const d = await api.get<OneResponse>(`/api/suppliers/${id}`);
      const s = d.supplier;
      setForm({
        id: s.id,
        agency_name: s.agency_name || "",
        contact_person: s.contact_person || "",
        mobile: s.mobile || "",
        gst_number: s.gst_number || "",
        address: s.address || "",
        notes: s.notes || "",
      });
    } catch (err) {
      toast(errorMessage(err), "error");
    }
  }

  async function onSave() {
    if (!form) return;
    const name = form.agency_name.trim();
    if (!name) {
      toast("Agency name required.", "error");
      return;
    }
    const payload = {
      agency_name: name,
      contact_person: form.contact_person.trim(),
      mobile: form.mobile.trim(),
      gst_number: form.gst_number.trim(),
      address: form.address.trim(),
      notes: form.notes.trim(),
    };
    setSaving(true);
    try {
      if (form.id !== null) {
        await api.put(`/api/suppliers/${form.id}`, payload);
        toast("Supplier updated.");
      } else {
        await api.post("/api/suppliers", payload);
        toast("Supplier added.");
      }
      setForm(null);
      await queryClient.invalidateQueries({ queryKey: ["suppliers"] });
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
      await api.delete(`/api/suppliers/${del.id}`);
      toast("Supplier deleted.");
      setDel(null);
      await queryClient.invalidateQueries({ queryKey: ["suppliers"] });
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setDeleting(false);
    }
  }

  const set = (k: keyof FormState) => (e: { target: { value: string } }) =>
    setForm((f) => (f ? { ...f, [k]: e.target.value } : f));

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-center">
          <div className="col-12 col-md-5">
            <h6 className="fw-bold mb-0">
              Stockists{" "}
              <span className="text-muted fw-normal">{suppliers ? `${suppliers.length} stockist(s)` : ""}</span>
            </h6>
          </div>
          <div className="col-7 col-md-4">
            <input className="form-control" placeholder="Search…" value={input} onChange={(e) => setInput(e.target.value)} />
          </div>
          <div className="col-5 col-md-3 text-end">
            {can("supplier.create") && (
              <button type="button" className="btn btn-brand w-100" onClick={() => setForm({ ...EMPTY_FORM })}>
                + Add
              </button>
            )}
          </div>
        </div>
      </div>

      <div className="card-s p-3">
        <div className="table-responsive">
          <table className="table table-hover align-middle mb-0">
            <thead>
              <tr>
                <th>Agency</th>
                <th>Contact</th>
                <th>Mobile</th>
                <th>GST No.</th>
                <th className="text-center">Actions</th>
              </tr>
            </thead>
            <tbody>
              {suppliers?.map((s) => (
                <tr key={s.id}>
                  <td className="fw-semibold">{s.agency_name}</td>
                  <td>{s.contact_person || "-"}</td>
                  <td>{s.mobile || "-"}</td>
                  <td>
                    <small>{s.gst_number || "-"}</small>
                  </td>
                  <td className="text-center">
                    {can("supplier.edit") && (
                      <button type="button" className="btn btn-sm btn-outline-primary me-1" title="Edit" onClick={() => openEdit(s.id)}>
                        Edit
                      </button>
                    )}
                    {can("supplier.delete") && (
                      <button
                        type="button"
                        className="btn btn-sm btn-outline-danger"
                        title="Delete"
                        onClick={() => setDel({ id: s.id, name: s.agency_name })}
                      >
                        Delete
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {suppliers && suppliers.length === 0 && <div className="text-muted text-center py-4">No stockists yet.</div>}
      </div>

      {form && (
        <Modal
          title={form.id !== null ? "Edit Supplier" : "Add Supplier"}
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
              <Field id="supplierAgencyName" label="Agency Name *" wrap="mb-2" value={form.agency_name} onChange={set("agency_name")} />
              <div className="row g-2 mb-2">
                <Field id="supplierContactPerson" label="Contact Person" wrap="col-6" value={form.contact_person} onChange={set("contact_person")} />
                <Field id="supplierMobile" label="Mobile" wrap="col-6" value={form.mobile} onChange={set("mobile")} />
              </div>
              <Field id="supplierGst" label="GST Number" wrap="mb-2" value={form.gst_number} onChange={set("gst_number")} />
              <Field id="supplierAddress" label="Address" wrap="mb-2" as="textarea" rows={2} value={form.address} onChange={set("address")} />
              <Field id="supplierNotes" label="Notes" wrap="mb-2" value={form.notes} onChange={set("notes")} />
            </form>
          </div>
        </Modal>
      )}

      {del && <ConfirmDeleteModal name={del.name} busy={deleting} onConfirm={onConfirmDelete} onClose={() => setDel(null)} />}
    </>
  );
}
