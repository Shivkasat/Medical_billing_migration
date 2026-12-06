import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useSaAction } from "./saHooks";
import { SA_BASE } from "./saTypes";

const switches = [
  ["enabled", "Enable Gmail"], ["manual", "Manual email"], ["automatic", "Automatic reminders"],
  ["bulk", "Bulk reminders"], ["invoice", "Invoices"], ["reminder", "Payment reminders"],
] as const;

type Policy = Record<(typeof switches)[number][0], boolean> & {
  daily_limit: number | null;
  monthly_limit: number | null;
  attachment_mb: number;
};

export default function SaGmailCard({ clientId }: { clientId: number }) {
  const path = `${SA_BASE}/clients/${clientId}/gmail-policy`;
  const query = useQuery({ queryKey: ["sa", "gmail-policy", clientId], queryFn: () => api.get<Policy>(path) });
  const [draft, setDraft] = useState<Policy | null>(null);
  const { busy, run } = useSaAction();
  const policy = draft ?? query.data;
  if (!policy) return <div className="card p-3 mb-3">{query.isError ? "Could not load Email Management." : "Loading email policy…"}</div>;
  return <form className="card p-3 mb-3" onSubmit={(e) => {
    e.preventDefault();
    void run(async () => { await api.put(path, policy); return { message: "Email policy saved." }; }, () => setDraft(null));
  }}>
    <h5>Email Management</h5>
    <div className="d-flex gap-3 flex-wrap">
      {switches.map(([key, label]) => <label className="form-check" key={key}>
        <input className="form-check-input" type="checkbox" checked={policy[key]} onChange={(e) => setDraft({ ...policy, [key]: e.target.checked })} /> {label}
      </label>)}
    </div>
    <div className="row g-2 mb-3">
      <label className="col-sm-4">Daily Gmail limit<input type="number" min="1" max="400" className="form-control" placeholder="Default 400" value={policy.daily_limit ?? ""} onChange={(e) => setDraft({ ...policy, daily_limit: e.target.value ? Number(e.target.value) : null })} /></label>
      <label className="col-sm-4">Monthly Gmail limit<input type="number" min="1" max="12400" className="form-control" placeholder="Optional" value={policy.monthly_limit ?? ""} onChange={(e) => setDraft({ ...policy, monthly_limit: e.target.value ? Number(e.target.value) : null })} /></label>
      <label className="col-sm-4">Attachment limit (MB)<input type="number" required min="1" max="10" className="form-control" value={policy.attachment_mb} onChange={(e) => setDraft({ ...policy, attachment_mb: Number(e.target.value) })} /></label>
    </div>
    <button className="btn btn-primary align-self-start" disabled={!!busy || !draft}>Save email policy</button>
  </form>;
}
