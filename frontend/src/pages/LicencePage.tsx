import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { ApiError, api } from "../lib/api";
import { ACTION_HINT, STATE_LABEL, normaliseKey, type LicenceDetails } from "../lib/licence";
import { LICENCE_STATUS_KEY } from "../auth/FirstRunGate";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";

// Desktop bundle only (S3c). Licence status for any signed-in user; "Check now", "Activate again" and "Deactivate this computer" for the owner.
const DETAILS_KEY = ["licence", "details"] as const;

function when(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

export default function LicencePage() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [key, setKey] = useState("");
  const [confirmOpen, setConfirmOpen] = useState(false);
  const details = useQuery<LicenceDetails, Error>({ queryKey: DETAILS_KEY, queryFn: () => api.get<LicenceDetails>("/api/license/details") });

  const refreshAll = () => {
    void qc.invalidateQueries({ queryKey: DETAILS_KEY });
    void qc.invalidateQueries({ queryKey: LICENCE_STATUS_KEY });
  };
  const fail = (err: unknown) => toast(err instanceof ApiError ? err.message : "The request failed.", "error");

  const check = useMutation({
    mutationFn: () => api.post<LicenceDetails & { outcome: string }>("/api/license/refresh"),
    onSuccess: (r) => {
      toast(r.outcome === "ok" ? "Licence checked: valid." : r.outcome === "offline" ? "No internet connection: the last check is still used." : "The licence server did not renew the licence.", r.outcome === "ok" ? "success" : "warning");
      refreshAll();
    },
    onError: fail,
  });
  const activate = useMutation({
    mutationFn: () => api.post("/api/license/activate", { license_key: normaliseKey(key) }),
    onSuccess: () => { setKey(""); toast("Activated again.", "success"); refreshAll(); },
    onError: fail,
  });
  const deactivate = useMutation({
    mutationFn: () => api.post("/api/license/deactivate", { confirm: true }),
    onSuccess: () => { setConfirmOpen(false); toast("This computer was deactivated. The shop is read-only until you activate again.", "warning"); refreshAll(); },
    onError: (e) => { setConfirmOpen(false); fail(e); },
  });

  if (details.isPending) return <div className="text-center text-muted py-5">Loading…</div>;
  if (details.isError) return <div className="alert alert-danger">{details.error.message}</div>;
  const d = details.data;
  const owner = !!user?.is_owner;
  const rows: [string, string][] = [
    ["Status", STATE_LABEL[d.state] ?? d.state],
    ["Shop id", d.tenant_id ?? "—"],
    ["Plan", d.plan ? `${d.plan}${d.term ? ` (${d.term})` : ""}` : "—"],
    ["Valid from", when(d.starts_at)],
    ["Valid until", when(d.expires_at)],
    ["Last successful check", when(d.last_refresh_ok_at)],
    ["Works offline until", when(d.grace_deadline)],
    ["Offline allowance", d.offline_grace_days ? `${d.offline_grace_days} days` : "—"],
    ["Limits", d.limits && Object.keys(d.limits).length ? Object.entries(d.limits).map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`).join(", ") : "—"],
  ];

  return (
    <div style={{ maxWidth: 720 }}>
      <h5 className="mb-3">Licence</h5>
      <div className={`alert ${d.writable ? "alert-success" : "alert-danger"} py-2`}>
        <strong>{d.writable ? "Billing is on." : "Read-only mode."}</strong> {d.message}
        {d.action && ACTION_HINT[d.action] ? <div className="small mt-1">{ACTION_HINT[d.action]}</div> : null}
      </div>
      <table className="table table-sm">
        <tbody>{rows.map(([k, v]) => <tr key={k}><th className="w-50 fw-normal text-muted">{k}</th><td>{v}</td></tr>)}</tbody>
      </table>
      {d.last_error && <div className="small text-muted mb-3">Last problem talking to the licence server: {d.last_error}</div>}

      {owner ? (
        <>
          <button type="button" className="btn btn-brand me-2" onClick={() => check.mutate()} disabled={check.isPending}>{check.isPending ? "Checking…" : "Check now"}</button>
          <button type="button" className="btn btn-outline-danger" onClick={() => setConfirmOpen(true)} disabled={d.state === "unlicensed"}>Deactivate this computer</button>
          <form className="mt-4" onSubmit={(e: FormEvent) => { e.preventDefault(); if (normaliseKey(key).length >= 10) activate.mutate(); }}>
            <label className="form-label" htmlFor="relicence">Activate again with a licence key</label>
            <div className="input-group">
              <input id="relicence" className="form-control" placeholder="MVLK-XXXXX-XXXXX-XXXXX-XXXXX" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value.toUpperCase())} />
              <button type="submit" className="btn btn-outline-secondary" disabled={activate.isPending || normaliseKey(key).length < 10}>{activate.isPending ? "Activating…" : "Activate"}</button>
            </div>
            <div className="form-text">Use this after a hardware change, a renewed key or a reinstall. It must be the key of this shop.</div>
          </form>
        </>
      ) : <p className="text-muted small">Only the shop owner can check, deactivate or activate again.</p>}

      {confirmOpen && (
        <Modal
          title="Deactivate this computer?"
          onClose={() => setConfirmOpen(false)}
          footer={<>
            <button type="button" className="btn btn-secondary" onClick={() => setConfirmOpen(false)}>Cancel</button>
            <button type="button" className="btn btn-danger" onClick={() => deactivate.mutate()} disabled={deactivate.isPending}>Deactivate</button>
          </>}
        >
          The licence slot of this computer is given back and the shop becomes read-only here until you activate again. Your data is not deleted.
        </Modal>
      )}
    </div>
  );
}
