import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { fc } from "../lib/format";
import { useDebounced, useToastOnError } from "../lib/hooks";
import { useMergedCustomers } from "../lib/queries";
import type { Customer } from "../lib/sales";
import ConfirmDeleteModal from "../ui/ConfirmDeleteModal";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";

// Config section, "Customers" pill (D34, NEW screen; pattern = ManufacturersPane). API: routers/customer_records.py.
// Shows only the SAVED customers (rows of GET /api/customers/merged with source "saved"); customers made by bills stay on the
// Ledger tab and need nothing here. Add = customer.create, Edit = customer.edit, Delete = customer.delete.
// Mobile is required, unique per shop and stored exactly as typed. Editing it does NOT move old bills (plain strings, no FK) -
// the form says so. Delete only removes the saved entry: its bills show up again as a "bills only" customer.
interface FormState {
  id: number | null; // null = Add
  oldMobile: string;
  name: string;
  mobile: string;
  address: string;
  notes: string;
}

const EMPTY_FORM: FormState = { id: null, oldMobile: "", name: "", mobile: "", address: "", notes: "" };

export default function CustomersPane() {
  const { can } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();

  const [input, setInput] = useState("");
  const [form, setForm] = useState<FormState | null>(null);
  const [saving, setSaving] = useState(false);
  const [del, setDel] = useState<{ id: number; name: string } | null>(null);
  const [deleting, setDeleting] = useState(false);

  const q = useDebounced(input.trim().toLowerCase());
  const list = useMergedCustomers();
  useToastOnError(list);
  const saved: Customer[] = (list.data?.customers ?? []).filter((c) => c.source === "saved");
  const rows = q ? saved.filter((c) => c.customer_name.toLowerCase().includes(q) || (c.customer_phone || "").includes(q)) : saved;

  function openEdit(c: Customer) {
    if (c.id == null) return;
    setForm({ id: c.id, oldMobile: c.customer_phone || "", name: c.customer_name, mobile: c.customer_phone || "", address: c.address || "", notes: c.notes || "" });
  }

  async function onSave() {
    if (!form) return;
    const name = form.name.trim();
    const mobile = form.mobile.trim();
    if (!name) return void toast("Customer name required.", "error");
    if (!mobile) return void toast("Customer mobile required.", "error");
    const payload = { name, mobile, address: form.address.trim(), notes: form.notes.trim() };
    setSaving(true);
    try {
      if (form.id !== null) {
        await api.put(`/api/customers/${form.id}`, payload);
        toast("Customer updated.");
      } else {
        await api.post("/api/customers", payload);
        toast("Customer added.");
      }
      setForm(null);
      await queryClient.invalidateQueries({ queryKey: ["customers"] });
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
      await api.delete(`/api/customers/${del.id}`);
      toast("Customer deleted.");
      setDel(null);
      await queryClient.invalidateQueries({ queryKey: ["customers"] });
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setDeleting(false);
    }
  }

  const set = (k: keyof FormState) => (e: { target: { value: string } }) => setForm((f) => (f ? { ...f, [k]: e.target.value } : f));
  const mobileChanged = form !== null && form.id !== null && form.mobile.trim() !== form.oldMobile;

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-center">
          <div className="col-12 col-md-4">
            <h6 className="fw-bold mb-0">
              Customers <span className="text-muted fw-normal">{list.isSuccess ? `${saved.length} saved customer(s)` : ""}</span>
            </h6>
          </div>
          <div className="col-12 col-md-4">
            <input className="form-control" placeholder="Search name, mobile…" value={input} onChange={(e) => setInput(e.target.value)} />
          </div>
          <div className="col-12 col-md-4 d-flex gap-2 justify-content-md-end">
            {can("customer.create") && (
              <button type="button" className="btn btn-brand" onClick={() => setForm({ ...EMPTY_FORM })}>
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
                <th>Name</th>
                <th>Mobile</th>
                <th>Address</th>
                <th>Bills</th>
                <th>Total Due</th>
                <th className="text-center">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.id ?? c.customer_phone}>
                  <td className="fw-semibold">{c.customer_name}</td>
                  <td>{c.customer_phone || "-"}</td>
                  <td>
                    <small>{c.address || "-"}</small>
                  </td>
                  <td>{c.total_bills}</td>
                  <td>{c.total_due > 0 ? fc(c.total_due) : "—"}</td>
                  <td className="text-center">
                    {can("customer.edit") && (
                      <button type="button" className="btn btn-sm btn-outline-primary me-1" title="Edit" onClick={() => openEdit(c)}>
                        Edit
                      </button>
                    )}
                    {can("customer.delete") && c.id != null && (
                      <button type="button" className="btn btn-sm btn-outline-danger" title="Delete" onClick={() => setDel({ id: c.id as number, name: c.customer_name })}>
                        Delete
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {list.isSuccess && rows.length === 0 && <div className="text-muted text-center py-4">No saved customers yet. Bills se bane customers Ledger tab mein dikhte hain.</div>}
        <div className="text-muted small mt-2">Delete sirf saved entry hatata hai — uske bills Ledger mein wapas "bills only" customer ban kar dikhte hain.</div>
      </div>

      {form && (
        <Modal
          title={form.id !== null ? "Edit Customer" : "Add Customer"}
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
                <Field id="custCfgName" label="Name *" wrap="col-7" value={form.name} onChange={set("name")} />
                <Field id="custCfgMobile" label="Mobile *" wrap="col-5" value={form.mobile} onChange={set("mobile")} />
              </div>
              {mobileChanged && (
                <div className="alert alert-warning py-2 small">
                  Mobile badalne se purane bills purane number par hi rahenge — naye number ka ledger khaali shuru hoga, aur purana number Ledger mein "bills only" customer ban jayega.
                </div>
              )}
              <Field id="custCfgAddress" label="Address" wrap="mb-2" as="textarea" rows={2} value={form.address} onChange={set("address")} />
              <Field id="custCfgNotes" label="Notes" wrap="mb-2" value={form.notes} onChange={set("notes")} />
            </form>
          </div>
        </Modal>
      )}

      {del && <ConfirmDeleteModal name={del.name} busy={deleting} onConfirm={onConfirmDelete} onClose={() => setDel(null)} />}
    </>
  );
}
