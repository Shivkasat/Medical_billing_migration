import { useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { useDebounced, useToastOnError } from "../lib/hooks";
import type { Doctor } from "../lib/queries";
import ConfirmDeleteModal from "../ui/ConfirmDeleteModal";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";

// Config section, "Doctors" pill (D34, NEW screen; pattern = ManufacturersPane). API: routers/doctors.py.
// List = any logged-in user; Add = doctor.create, Edit = doctor.edit, Delete = doctor.delete.
// Registration no. is optional, stored UPPER-case, unique per shop when filled. Bills keep the doctor as plain text, so
// editing / deleting a doctor here never changes old bills.
interface FormState {
  id: number | null; // null = Add
  name: string;
  registration_no: string;
  mobile: string;
  address: string;
  notes: string;
}

const EMPTY_FORM: FormState = { id: null, name: "", registration_no: "", mobile: "", address: "", notes: "" };

export default function DoctorsPane() {
  const { can } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();

  const [input, setInput] = useState("");
  const [form, setForm] = useState<FormState | null>(null);
  const [saving, setSaving] = useState(false);
  const [del, setDel] = useState<{ id: number; name: string } | null>(null);
  const [deleting, setDeleting] = useState(false);

  const q = useDebounced(input.trim());
  const list = useQuery({
    queryKey: ["doctors", "list", q],
    queryFn: () => api.get<{ doctors: Doctor[] }>(q ? `/api/doctors?q=${encodeURIComponent(q)}` : "/api/doctors"),
    placeholderData: keepPreviousData,
  });
  useToastOnError(list);
  const rows = list.data?.doctors;

  function openEdit(d: Doctor) {
    setForm({ id: d.id, name: d.name || "", registration_no: d.registration_no || "", mobile: d.mobile || "", address: d.address || "", notes: d.notes || "" });
  }

  async function onSave() {
    if (!form) return;
    const name = form.name.trim();
    if (!name) return void toast("Doctor name required.", "error");
    const payload = { name, registration_no: form.registration_no.trim().toUpperCase(), mobile: form.mobile.trim(), address: form.address.trim(), notes: form.notes.trim() };
    setSaving(true);
    try {
      if (form.id !== null) {
        await api.put(`/api/doctors/${form.id}`, payload);
        toast("Doctor updated.");
      } else {
        await api.post("/api/doctors", payload);
        toast("Doctor added.");
      }
      setForm(null);
      await queryClient.invalidateQueries({ queryKey: ["doctors"] });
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
      await api.delete(`/api/doctors/${del.id}`);
      toast("Doctor deleted.");
      setDel(null);
      await queryClient.invalidateQueries({ queryKey: ["doctors"] });
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setDeleting(false);
    }
  }

  const set = (k: keyof FormState) => (e: { target: { value: string } }) => setForm((f) => (f ? { ...f, [k]: e.target.value } : f));

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-center">
          <div className="col-12 col-md-4">
            <h6 className="fw-bold mb-0">
              Doctors <span className="text-muted fw-normal">{rows ? `${rows.length} doctor(s)` : ""}</span>
            </h6>
          </div>
          <div className="col-12 col-md-4">
            <input className="form-control" placeholder="Search name, reg. no., mobile…" value={input} onChange={(e) => setInput(e.target.value)} />
          </div>
          <div className="col-12 col-md-4 d-flex gap-2 justify-content-md-end">
            {can("doctor.create") && (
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
                <th>Reg. No.</th>
                <th>Mobile</th>
                <th>Address</th>
                <th className="text-center">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows?.map((d) => (
                <tr key={d.id}>
                  <td className="fw-semibold">{d.name}</td>
                  <td>{d.registration_no || "-"}</td>
                  <td>{d.mobile || "-"}</td>
                  <td>
                    <small>{d.address || "-"}</small>
                  </td>
                  <td className="text-center">
                    {can("doctor.edit") && (
                      <button type="button" className="btn btn-sm btn-outline-primary me-1" title="Edit" onClick={() => openEdit(d)}>
                        Edit
                      </button>
                    )}
                    {can("doctor.delete") && (
                      <button type="button" className="btn btn-sm btn-outline-danger" title="Delete" onClick={() => setDel({ id: d.id, name: d.name })}>
                        Delete
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {rows && rows.length === 0 && <div className="text-muted text-center py-4">No doctors yet.</div>}
      </div>

      {form && (
        <Modal
          title={form.id !== null ? "Edit Doctor" : "Add Doctor"}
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
                <Field id="docCfgName" label="Name *" wrap="col-8" value={form.name} onChange={set("name")} />
                <Field id="docCfgReg" label="Reg. No." wrap="col-4" value={form.registration_no} onChange={set("registration_no")} />
              </div>
              <Field id="docCfgMobile" label="Mobile" wrap="mb-2" value={form.mobile} onChange={set("mobile")} />
              <Field id="docCfgAddress" label="Address" wrap="mb-2" as="textarea" rows={2} value={form.address} onChange={set("address")} />
              <Field id="docCfgNotes" label="Notes" wrap="mb-2" value={form.notes} onChange={set("notes")} />
            </form>
          </div>
        </Modal>
      )}

      {del && <ConfirmDeleteModal name={del.name} busy={deleting} onConfirm={onConfirmDelete} onClose={() => setDel(null)} />}
    </>
  );
}
