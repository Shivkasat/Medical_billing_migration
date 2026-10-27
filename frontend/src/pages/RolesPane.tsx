import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { setModuleChecked, summarizeModule } from "../lib/permissionModules";
import { useRoles, type Role } from "../lib/queries";
import ConfirmDeleteModal from "../ui/ConfirmDeleteModal";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";

// Roles pane of the Employees screen (Step 8m): legacy roles.html (list + inline rename + delete), role_form.html (create) and
// role_permissions.html (the checkbox grid, one card per module). Backend: routers/roles.py (Step 5b, D26).
interface GridPermission {
  code: string;
  label: string;
  checked: boolean;
}
interface GridModule {
  module: string;
  permissions: GridPermission[];
}
interface Grid {
  role: { id: number; name: string };
  modules: GridModule[];
}

// One card of the permission grid: header checkbox ("Select all", tri-state, derived from the children) + child checkboxes.
function ModuleCard({
  module,
  checked,
  onToggleCode,
  onToggleModule,
}: {
  module: GridModule;
  checked: ReadonlySet<string>;
  onToggleCode: (code: string, on: boolean) => void;
  onToggleModule: (codes: string[], on: boolean) => void;
}) {
  const codes = module.permissions.map((p) => p.code);
  const { state, selected, total } = summarizeModule(codes, checked);
  const parentRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (parentRef.current) parentRef.current.indeterminate = state === "some"; // not an HTML attribute — DOM property only
  }, [state]);
  const parentId = `perm-module-${module.module.replace(/\s+/g, "-")}`;

  return (
    <div className="card-s perm-module p-3 h-100">
      <div className="d-flex align-items-center justify-content-between gap-2 mb-2">
        <h6 className="fw-bold mb-0">{module.module}</h6>
        <span className="text-muted small">
          {selected} of {total} selected
        </span>
      </div>
      <div className="form-check perm-check mb-2 pb-2 border-bottom">
        <input
          ref={parentRef}
          className="form-check-input"
          type="checkbox"
          id={parentId}
          checked={state === "all"}
          aria-checked={state === "some" ? "mixed" : state === "all"}
          onChange={(e) => onToggleModule(codes, e.target.checked)}
        />
        <label className="form-check-label fw-semibold" htmlFor={parentId}>
          Select all
        </label>
      </div>
      {module.permissions.map((p) => (
        <div className="form-check perm-check" key={p.code}>
          <input
            className="form-check-input"
            type="checkbox"
            id={`perm-${p.code}`}
            checked={checked.has(p.code)}
            onChange={(e) => onToggleCode(p.code, e.target.checked)}
          />
          <label className="form-check-label" htmlFor={`perm-${p.code}`}>
            {p.label}
          </label>
        </div>
      ))}
    </div>
  );
}

export default function RolesPane() {
  const { can } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const roles = useRoles();
  useToastOnError(roles);

  const [name, setName] = useState<{ mode: "create" | "rename"; id: number | null; value: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [del, setDel] = useState<Role | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [grid, setGrid] = useState<{ data: Grid; checked: Set<string> } | null>(null);

  const rows = roles.data?.roles;
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["roles"] });

  async function openGrid(id: number) {
    try {
      const data = await api.get<Grid>(`/api/roles/${id}/permissions`);
      const checked = new Set(data.modules.flatMap((m) => m.permissions.filter((p) => p.checked).map((p) => p.code)));
      setGrid({ data, checked });
    } catch (err) {
      toast(errorMessage(err), "error");
    }
  }

  async function onSaveName() {
    if (!name) return;
    if (!name.value.trim()) return toast("Role name is required.", "error");
    setSaving(true);
    try {
      if (name.mode === "create") {
        const res = await api.post<{ id: number; message: string }>("/api/roles", { name: name.value });
        toast(res.message);
        setName(null);
        await refresh();
        await openGrid(res.id); // legacy: creating a role lands on its permission grid
      } else {
        const res = await api.put<{ message: string }>(`/api/roles/${name.id}`, { name: name.value });
        toast(res.message);
        setName(null);
        await refresh();
      }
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
      const res = await api.delete<{ message: string }>(`/api/roles/${del.id}`);
      toast(res.message);
      setDel(null);
      await refresh();
    } catch (err) {
      toast(errorMessage(err), "error");
      setDel(null);
    } finally {
      setDeleting(false);
    }
  }

  async function onSaveGrid() {
    if (!grid) return;
    setSaving(true);
    try {
      const res = await api.put<{ message: string }>(`/api/roles/${grid.data.role.id}/permissions`, {
        permission_codes: [...grid.checked],
      });
      toast(res.message);
      setGrid(null);
      void queryClient.invalidateQueries({ queryKey: ["auth", "me"] }); // the signed-in user may hold this role
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setSaving(false);
    }
  }

  function toggleCode(code: string, on: boolean) {
    setGrid((g) => {
      if (!g) return g;
      const next = new Set(g.checked);
      if (on) next.add(code);
      else next.delete(code);
      return { ...g, checked: next };
    });
  }

  function toggleModule(codes: string[], on: boolean) {
    setGrid((g) => (g ? { ...g, checked: setModuleChecked(g.checked, codes, on) } : g));
  }

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-center">
          <div className="col-12 col-md-8">
            <h6 className="fw-bold mb-0">
              Roles <span className="text-muted fw-normal">{rows ? `(${rows.length})` : ""}</span>
            </h6>
          </div>
          <div className="col-12 col-md-4 text-md-end">
            {can("user_management.create") && (
              <button type="button" className="btn btn-brand" onClick={() => setName({ mode: "create", id: null, value: "" })}>
                + Create Role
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
                <th>Role</th>
                <th>Employees</th>
                <th className="text-center">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows?.map((r) => (
                <tr key={r.id}>
                  <td className="fw-semibold">
                    {r.name} {r.is_system && <span className="badge bg-dark">System</span>}
                  </td>
                  <td>{r.user_count}</td>
                  <td className="text-center">
                    {r.is_system ? (
                      <span className="text-muted small">Owner role always has all permissions</span>
                    ) : (
                      <>
                        {can("user_management.edit") && (
                          <>
                            <button type="button" className="btn btn-sm btn-outline-primary me-1" onClick={() => openGrid(r.id)}>
                              Permissions
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm btn-outline-secondary me-1"
                              onClick={() => setName({ mode: "rename", id: r.id, value: r.name })}
                            >
                              Rename
                            </button>
                          </>
                        )}
                        {can("user_management.delete") && (
                          <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => setDel(r)}>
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
        {rows && rows.length === 0 && <div className="text-muted text-center py-4">No roles yet.</div>}
      </div>

      {name && (
        <Modal
          title={name.mode === "create" ? "Create Role" : "Rename Role"}
          onClose={() => setName(null)}
          footer={
            <>
              <button type="button" className="btn btn-secondary" onClick={() => setName(null)}>
                Cancel
              </button>
              <button type="button" className="btn btn-brand" onClick={onSaveName} disabled={saving}>
                {name.mode === "create" ? "Create & Set Permissions" : "Save"}
              </button>
            </>
          }
        >
          <div className="modal-body">
            <form onSubmit={(e) => e.preventDefault()}>
              <Field
                id="roleName"
                label="Role Name *"
                value={name.value}
                placeholder="e.g. Senior Cashier, Warehouse Staff"
                onChange={(e) => setName({ ...name, value: e.target.value })}
              />
            </form>
          </div>
        </Modal>
      )}

      {grid && (
        <Modal
          title={`Permissions · ${grid.data.role.name}`}
          size="xl"
          onClose={() => setGrid(null)}
          footer={
            <>
              <button type="button" className="btn btn-secondary" onClick={() => setGrid(null)}>
                Cancel
              </button>
              <button type="button" className="btn btn-brand" onClick={onSaveGrid} disabled={saving}>
                Save Permissions
              </button>
            </>
          }
        >
          <div className="modal-body">
            <p className="text-muted">
              Check the actions <strong>{grid.data.role.name}</strong> is allowed to perform. Unchecked = denied.
            </p>
            <div className="row g-3">
              {grid.data.modules.map((m) => (
                <div className="col-md-6 col-lg-4" key={m.module}>
                  <ModuleCard module={m} checked={grid.checked} onToggleCode={toggleCode} onToggleModule={toggleModule} />
                </div>
              ))}
            </div>
          </div>
        </Modal>
      )}

      {del && <ConfirmDeleteModal name={del.name} busy={deleting} onConfirm={onConfirmDelete} onClose={() => setDel(null)} />}
    </>
  );
}
