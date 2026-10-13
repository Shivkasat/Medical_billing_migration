import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { useRoles, type Employee } from "../lib/queries";
import ConfirmDeleteModal from "../ui/ConfirmDeleteModal";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";
import RolesPane from "./RolesPane";

// Port of the legacy Employees (/employees: employees.html + employee_form.html) and Roles (/roles: roles.html) pages of the
// Flask app (Step 8m) onto the JSON API of Steps 5a / 5b (backend routers/employees.py, routers/roles.py, decision D26).
// One screen, two pills: the legacy "Roles" / "Employees" navbar buttons switch between the two pages. The add / edit employee
// form (a separate page in Flask) is a modal here, like every other form of the portal.
type Pane = "employees" | "roles";

interface ListResponse {
  employees: Employee[];
  limit: { used: number; max: number | null };
}

interface FormState {
  id: number | null; // null = Add
  name: string;
  mobile: string;
  username: string;
  password: string;
  role_id: string;
  status: string;
  notes: string;
}

export default function EmployeesPage() {
  const [pane, setPane] = useState<Pane>("employees");
  return (
    <>
      <ul className="nav nav-pills mb-3 flex-wrap gap-1">
        {(["employees", "roles"] as const).map((p) => (
          <li className="nav-item" key={p}>
            <button type="button" className={`nav-link${pane === p ? " active" : ""}`} onClick={() => setPane(p)}>
              {p === "employees" ? "Employees" : "Roles"}
            </button>
          </li>
        ))}
      </ul>
      {pane === "employees" ? <EmployeesPane /> : <RolesPane />}
    </>
  );
}

function EmployeesPane() {
  const { can } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();

  const list = useQuery({ queryKey: ["employees", "list"], queryFn: () => api.get<ListResponse>("/api/employees") });
  const roles = useRoles();
  useToastOnError(list);
  useToastOnError(roles);

  const [form, setForm] = useState<FormState | null>(null);
  const [saving, setSaving] = useState(false);
  const [del, setDel] = useState<Employee | null>(null);
  const [deleting, setDeleting] = useState(false);

  const employees = list.data?.employees;
  // Flask dropdown: every role of the shop, ordered by name (the Owner role included — K31 in PROJECT_DOCS).
  const roleOptions = [...(roles.data?.roles ?? [])].sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));

  const refresh = () => Promise.all([queryClient.invalidateQueries({ queryKey: ["employees"] }), queryClient.invalidateQueries({ queryKey: ["roles"] })]);

  function openAdd() {
    setForm({ id: null, name: "", mobile: "", username: "", password: "", role_id: roleOptions[0] ? String(roleOptions[0].id) : "", status: "active", notes: "" });
  }

  async function openEdit(id: number) {
    try {
      const e = (await api.get<{ employee: Employee }>(`/api/employees/${id}`)).employee;
      setForm({
        id: e.id,
        name: e.name || "",
        mobile: e.mobile || "",
        username: e.username,
        password: "",
        role_id: String(e.role_id),
        status: e.status === "inactive" ? "inactive" : "active",
        notes: e.notes || "",
      });
    } catch (err) {
      toast(errorMessage(err), "error");
    }
  }

  async function onSave() {
    if (!form) return;
    // Same messages as the server, so a blank field never needs a round trip (Flask had HTML `required` on these).
    if (!form.name.trim()) return toast("Name is required.", "error");
    if (form.id === null && !form.username.trim()) return toast("Username is required.", "error");
    if (form.id === null && !form.password.trim()) return toast("Password is required.", "error");
    if (!form.role_id) return toast("Select a valid role.", "error");
    setSaving(true);
    try {
      if (form.id === null) {
        const res = await api.post<{ message: string }>("/api/employees", {
          name: form.name,
          mobile: form.mobile,
          username: form.username,
          password: form.password,
          role_id: Number(form.role_id),
          notes: form.notes,
        });
        toast(res.message);
      } else {
        const res = await api.put<{ message: string }>(`/api/employees/${form.id}`, {
          name: form.name,
          mobile: form.mobile,
          role_id: Number(form.role_id),
          status: form.status,
          notes: form.notes,
          ...(form.password.trim() ? { password: form.password } : {}), // blank = keep the current password
        });
        toast(res.message);
        void queryClient.invalidateQueries({ queryKey: ["auth", "me"] }); // the edited account may be the signed-in one
      }
      setForm(null);
      await refresh();
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setSaving(false);
    }
  }

  async function onToggle(e: Employee) {
    try {
      const res = await api.post<{ message: string }>(`/api/employees/${e.id}/toggle-status`);
      toast(res.message);
      void queryClient.invalidateQueries({ queryKey: ["auth", "me"] });
      await refresh();
    } catch (err) {
      toast(errorMessage(err), "error");
    }
  }

  async function onConfirmDelete() {
    if (!del) return;
    setDeleting(true);
    try {
      const res = await api.delete<{ message: string }>(`/api/employees/${del.id}`);
      toast(res.message);
      setDel(null);
      void queryClient.invalidateQueries({ queryKey: ["auth", "me"] });
      await refresh();
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setDeleting(false);
    }
  }

  const set = (k: keyof FormState) => (e: { target: { value: string } }) => setForm((f) => (f ? { ...f, [k]: e.target.value } : f));
  const limit = list.data?.limit;

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-center">
          <div className="col-12 col-md-8">
            <h6 className="fw-bold mb-0">
              Employees <span className="text-muted fw-normal">{employees ? `(${employees.length})` : ""}</span>
              {limit && (
                <span className="text-muted fw-normal ms-2 small">
                  {limit.used} of {limit.max ?? "?"} users on your plan
                </span>
              )}
            </h6>
          </div>
          <div className="col-12 col-md-4 text-md-end">
            {can("user_management.create") && (
              <button type="button" className="btn btn-brand" onClick={openAdd} disabled={!roles.data}>
                + Add Employee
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
                <th>Username</th>
                <th>Mobile</th>
                <th>Role</th>
                <th>Status</th>
                <th className="text-center">Actions</th>
              </tr>
            </thead>
            <tbody>
              {employees?.map((e) => (
                <tr key={e.id}>
                  <td className="fw-semibold">
                    {e.name} {e.is_owner && <span className="badge bg-dark">Owner</span>}
                  </td>
                  <td>{e.username}</td>
                  <td>{e.mobile || "—"}</td>
                  <td>{e.role_name}</td>
                  <td>
                    <span className={`badge bg-${e.status === "active" ? "success" : "secondary"}`}>{e.status}</span>
                  </td>
                  <td className="text-center">
                    {e.is_owner ? (
                      <span className="text-muted small">—</span>
                    ) : (
                      <>
                        {can("user_management.edit") && (
                          <>
                            <button type="button" className="btn btn-sm btn-outline-primary me-1" onClick={() => openEdit(e.id)}>
                              Edit
                            </button>
                            <button type="button" className="btn btn-sm btn-outline-warning me-1" onClick={() => onToggle(e)}>
                              {e.status === "active" ? "Deactivate" : "Activate"}
                            </button>
                          </>
                        )}
                        {can("user_management.delete") && (
                          <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => setDel(e)}>
                            Delete
                          </button>
                        )}
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {employees && employees.length === 0 && <div className="text-muted text-center py-4">No employees yet.</div>}
      </div>

      {form && (
        <Modal
          title={form.id !== null ? "Edit Employee" : "Add Employee"}
          onClose={() => setForm(null)}
          footer={
            <>
              <button type="button" className="btn btn-secondary" onClick={() => setForm(null)}>
                Cancel
              </button>
              <button type="button" className="btn btn-brand" onClick={onSave} disabled={saving}>
                {form.id !== null ? "Save Changes" : "Create Employee"}
              </button>
            </>
          }
        >
          <div className="modal-body">
            <form onSubmit={(e) => e.preventDefault()} autoComplete="off">
              <Field id="empName" label="Name *" wrap="mb-2" value={form.name} onChange={set("name")} />
              <Field id="empMobile" label="Mobile" wrap="mb-2" value={form.mobile} onChange={set("mobile")} />
              {form.id !== null ? (
                <div className="mb-2">
                  <label className="form-label" htmlFor="empUsername">
                    Username
                  </label>
                  <input id="empUsername" className="form-control" value={form.username} disabled readOnly />
                </div>
              ) : (
                <Field id="empUsername" label="Username *" wrap="mb-2" value={form.username} onChange={set("username")} autoComplete="off" />
              )}
              <Field
                id="empPassword"
                label={form.id !== null ? "New Password" : "Password *"}
                wrap="mb-2"
                type="password"
                autoComplete="new-password"
                placeholder={form.id !== null ? "Leave blank to keep current password" : ""}
                value={form.password}
                onChange={set("password")}
              />
              <div className="mb-2">
                <label className="form-label" htmlFor="empRole">
                  Role *
                </label>
                <select id="empRole" className="form-select" value={form.role_id} onChange={set("role_id")}>
                  {roleOptions.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </select>
              </div>
              {form.id !== null && (
                <div className="mb-2">
                  <label className="form-label" htmlFor="empStatus">
                    Status
                  </label>
                  <select id="empStatus" className="form-select" value={form.status} onChange={set("status")}>
                    <option value="active">Active</option>
                    <option value="inactive">Inactive</option>
                  </select>
                </div>
              )}
              <Field id="empNotes" label="Notes" wrap="mb-2" as="textarea" rows={2} value={form.notes} onChange={set("notes")} />
            </form>
          </div>
        </Modal>
      )}

      {del && <ConfirmDeleteModal name={del.name} busy={deleting} onConfirm={onConfirmDelete} onClose={() => setDel(null)} />}
    </>
  );
}
