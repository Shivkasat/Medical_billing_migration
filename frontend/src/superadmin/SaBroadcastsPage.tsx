import { useEffect, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { fmtDT } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import { useSaAction } from "./saHooks";
import { SA_BASE, type SaBroadcast } from "./saTypes";

// Port of superadmin/broadcasts.html: "New Broadcast" form (title, message, audience, client picker only for
// "Specific Client") on the left, the 50 most recent broadcasts on the right. As in Flask (tracker K35) a broadcast is
// only STORED here — no client screen shows it yet.
interface Data {
  broadcasts: SaBroadcast[];
  clients: { id: number; shop_name: string; client_code: string }[];
}

export default function SaBroadcastsPage() {
  const { busy, run } = useSaAction();
  const [title, setTitle] = useState("");
  const [message, setMessage] = useState("");
  const [audience, setAudience] = useState("all");
  const [target, setTarget] = useState("");

  useEffect(() => {
    document.title = "Broadcasts";
  }, []);

  const q = useQuery({ queryKey: ["sa", "broadcasts"], queryFn: () => api.get<Data>(`${SA_BASE}/broadcasts`) });
  useToastOnError(q);

  // The hidden <select> of the legacy form always had its first client selected.
  const firstClient = q.data?.clients[0]?.id;
  useEffect(() => {
    if (firstClient !== undefined) setTarget((t) => t || String(firstClient));
  }, [firstClient]);

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void run(
      () => api.post<{ message: string }>(`${SA_BASE}/broadcasts`, { title, message, audience, target_client_id: audience === "specific" ? target : "" }),
      () => {
        setTitle("");
        setMessage("");
        setAudience("all");
      },
    );
  }

  return (
    <div className="row g-4">
      <div className="col-md-5">
        <div className="card p-3">
          <h6 className="fw-bold mb-3">New Broadcast</h6>
          <form onSubmit={onSubmit}>
            <div className="mb-2">
              <label className="form-label" htmlFor="b-title">Title *</label>
              <input id="b-title" className="form-control" name="title" required value={title} onChange={(e) => setTitle(e.target.value)} />
            </div>
            <div className="mb-2">
              <label className="form-label" htmlFor="b-message">Message *</label>
              <textarea id="b-message" className="form-control" name="message" rows={4} required value={message} onChange={(e) => setMessage(e.target.value)} />
            </div>
            <div className="mb-2">
              <label className="form-label" htmlFor="audienceSelect">Audience</label>
              <select id="audienceSelect" className="form-select" name="audience" value={audience} onChange={(e) => setAudience(e.target.value)}>
                <option value="all">All Clients</option>
                <option value="trial">Trial Clients Only</option>
                <option value="active">Active Clients Only</option>
                <option value="specific">Specific Client</option>
              </select>
            </div>
            {audience === "specific" && (
              <div className="mb-3">
                <label className="form-label" htmlFor="b-target">Client</label>
                <select id="b-target" className="form-select" name="target_client_id" value={target} onChange={(e) => setTarget(e.target.value)}>
                  {q.data?.clients.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.shop_name} ({c.client_code})
                    </option>
                  ))}
                </select>
              </div>
            )}
            <button className="btn btn-primary w-100" type="submit" disabled={busy}>
              Send Broadcast
            </button>
          </form>
        </div>
      </div>

      <div className="col-md-7">
        <h6 className="fw-bold mb-3">Recent Broadcasts</h6>
        {q.data?.broadcasts.map((b) => (
          <div className="card p-3 mb-2" key={b.id}>
            <div className="d-flex justify-content-between">
              <strong>{b.title}</strong>
              <span className="badge bg-secondary">{b.audience}</span>
            </div>
            <p className="mb-1">{b.message}</p>
            <small className="text-muted">{fmtDT(b.created_at)}</small>
          </div>
        ))}
        {q.data && q.data.broadcasts.length === 0 && <p className="text-muted">No broadcasts sent yet.</p>}
      </div>
    </div>
  );
}
