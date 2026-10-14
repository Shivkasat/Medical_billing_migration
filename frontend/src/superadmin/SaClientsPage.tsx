import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { confirmAction, useSaAction } from "./saHooks";
import { SA_BASE, SA_ROOT, statusBadge, type SaClientRow } from "./saTypes";

// Port of superadmin/clients.html: search box (GET ?q=, submit button), "+ Create Client", table with
// View / Suspend-or-Activate / Delete per row. Flask flashed the result and reloaded the list; here the server's
// message is a toast and the list is refetched.
export default function SaClientsPage() {
  const [params, setParams] = useSearchParams();
  const q = (params.get("q") ?? "").trim();
  const [input, setInput] = useState(q);
  const { busy, run } = useSaAction();

  useEffect(() => {
    document.title = "Clients";
  }, []);

  const list = useQuery({
    queryKey: ["sa", "clients", q],
    queryFn: () => api.get<{ clients: SaClientRow[] }>(q ? `${SA_BASE}/clients?q=${encodeURIComponent(q)}` : `${SA_BASE}/clients`),
    placeholderData: keepPreviousData,
  });
  useToastOnError(list);

  function onSearch(e: FormEvent) {
    e.preventDefault();
    const next = input.trim();
    setParams(next ? { q: next } : {});
  }

  const clients = list.data?.clients;

  return (
    <>
      <div className="d-flex justify-content-between align-items-center mb-3 flex-wrap gap-2">
        <form className="d-flex" onSubmit={onSearch}>
          <input
            className="form-control me-2"
            name="q"
            placeholder="Search clients..."
            style={{ width: 260 }}
            value={input}
            onChange={(e) => setInput(e.target.value)}
          />
          <button className="btn btn-outline-secondary">Search</button>
        </form>
        <Link className="btn btn-primary" to={`${SA_ROOT}/clients/new`}>
          + Create Client
        </Link>
      </div>

      <div className="table-responsive">
        <table className="table table-bordered bg-white">
          <thead>
            <tr>
              <th>Code</th>
              <th>Shop</th>
              <th>Owner</th>
              <th>Plan</th>
              <th>Status</th>
              <th>Expiry</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {clients?.map((c) => (
              <tr key={c.id}>
                <td>{c.client_code}</td>
                <td>{c.shop_name}</td>
                <td>{c.owner_name}</td>
                <td>{c.plan_name}</td>
                <td>
                  <span className={`badge bg-${statusBadge(c.status, "warning")}`}>{c.status}</span>
                </td>
                <td>{c.subscription_expiry}</td>
                <td className="text-nowrap">
                  <Link className="btn btn-sm btn-outline-primary me-1" to={`${SA_ROOT}/clients/${c.id}`}>
                    View
                  </Link>
                  {c.status !== "suspended" ? (
                    <button
                      className="btn btn-sm btn-outline-danger me-1"
                      disabled={busy}
                      onClick={() => run(() => api.post<{ message: string }>(`${SA_BASE}/clients/${c.id}/suspend`))}
                    >
                      Suspend
                    </button>
                  ) : (
                    <button
                      className="btn btn-sm btn-outline-success me-1"
                      disabled={busy}
                      onClick={() => run(() => api.post<{ message: string }>(`${SA_BASE}/clients/${c.id}/activate`))}
                    >
                      Activate
                    </button>
                  )}
                  <button
                    className="btn btn-sm btn-outline-secondary"
                    disabled={busy}
                    onClick={() => {
                      if (!confirmAction(`Permanently delete ${c.shop_name}? This cannot be undone.`)) return;
                      void run(() => api.post<{ message: string }>(`${SA_BASE}/clients/${c.id}/delete`));
                    }}
                  >
                    Delete
                  </button>
                </td>
              </tr>
            ))}
            {!clients && (
              <tr>
                <td colSpan={7} className="text-muted text-center">
                  Loading…
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
