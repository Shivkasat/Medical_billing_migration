import { useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { ApiError, api } from "../lib/api";
import {
  ENTITY_LABEL, HEALTH_LABEL, ONBOARDING_LABEL, RECOVERY_STEPS, ago, canApproveMerge, cleanDeviceId, integritySummary, lagText, looksLikeUuid, mergeCounts, orderDevices, resultRows, summarize,
  type CloudDevice, type IntegrityReport, type Level, type MergeReport, type SyncStatus,
} from "../lib/sync";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";

// Desktop bundle only (S5e). The Sync page: state, last sync, pending / stuck changes, conflicts, devices of the shop, joining (pairing, merge approval), recovery and the
// integrity check against the cloud. Everything here is the owner's: the backend refuses anybody else. Nothing on this page changes money or stock by itself: the integrity
// check only REPORTS, and the repairs below are separate buttons that ask first.
const KEY = ["sync"] as const;
const LEVEL_CLASS: Record<Level, string> = { success: "alert-success", warning: "alert-warning", danger: "alert-danger", info: "alert-info" };

interface Conflict { id: number; entity_type: string; entity_uuid: string | null; field: string; local_value: string | null; remote_value: string | null; detected_at: string | null; resolved_at: string | null; resolution: string | null }
interface DocumentSummary { invoice: string | null; customer: string | null; total: number | string | null; lines: { name: string; quantity: number; free: number }[] }
interface DocumentReview { current: DocumentSummary; incoming: DocumentSummary; device: string; not_applied: boolean }
interface Failed {
  outgoing_count: number; incoming_count: number;
  outgoing: { id: number; event_type: string; attempts: number; reason: string | null; waits_for_server_upgrade: boolean }[];
  incoming: { id: number; event_type: string; status: string; reason: string | null }[];
}
interface OnboardingInfo { state: string | null; role: string | null; reason: string | null; prejoin_backup: unknown; merge: { id: number; state: string } | null; held_events: number }
interface Confirm { title: string; body: ReactNode; label: string; danger?: boolean; run: () => void }

function Card({ title, children, right }: { title: string; children: ReactNode; right?: ReactNode }) {
  return (
    <div className="card mb-3">
      <div className="card-header d-flex justify-content-between align-items-center py-2"><strong>{title}</strong>{right}</div>
      <div className="card-body py-2">{children}</div>
    </div>
  );
}
function Rows({ rows }: { rows: [string, string][] }) {
  if (!rows.length) return null;
  return <table className="table table-sm mb-2"><tbody>{rows.map(([k, v]) => <tr key={k}><th className="w-50 fw-normal text-muted text-capitalize">{k}</th><td>{v}</td></tr>)}</tbody></table>;
}

export default function SyncPage() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  const [allConflicts, setAllConflicts] = useState(false);
  const [identity, setIdentity] = useState("");
  const [pairing, setPairing] = useState("");
  const [result, setResult] = useState<{ title: string; data: Record<string, unknown> } | null>(null);
  const [review, setReview] = useState<DocumentReview | null>(null);
  const [integrity, setIntegrity] = useState<IntegrityReport | null>(null);
  const owner = !!user?.is_owner;
  const now = new Date();

  const refresh = () => void qc.invalidateQueries({ queryKey: KEY });
  const fail = (err: unknown) => toast(err instanceof ApiError ? err.message : "The request failed.", "error");
  const reviewBill = useMutation({ mutationFn: (id: number) => api.get<DocumentReview>(`/api/sync/conflicts/${id}/document`), onSuccess: setReview, onError: fail });
  const status = useQuery<SyncStatus, Error>({ queryKey: [...KEY, "status"], queryFn: () => api.get<SyncStatus>("/api/sync/status"), enabled: owner, refetchInterval: 10000, retry: false });
  const onboarding = useQuery<OnboardingInfo, Error>({ queryKey: [...KEY, "onboarding"], queryFn: () => api.get<OnboardingInfo>("/api/sync/onboarding"), enabled: owner && status.isSuccess, retry: false });
  const merge = useQuery<MergeReport, Error>({ queryKey: [...KEY, "merge"], queryFn: () => api.get<MergeReport>("/api/sync/merge"), enabled: owner && status.isSuccess && !!status.data?.merge, retry: false });
  const conflicts = useQuery<{ total: number; open: number; items: Conflict[] }, Error>({
    queryKey: [...KEY, "conflicts", allConflicts], queryFn: () => api.get(`/api/sync/conflicts?open_only=${allConflicts ? "false" : "true"}`), enabled: owner && status.isSuccess, retry: false });
  const failed = useQuery<Failed, Error>({ queryKey: [...KEY, "failed"], queryFn: () => api.get<Failed>("/api/sync/failed"), enabled: owner && status.isSuccess, retry: false });
  const devices = useQuery<{ devices: CloudDevice[]; last_seq: number }, Error>({
    queryKey: [...KEY, "devices"], queryFn: () => api.get("/api/sync/devices"), enabled: owner && !!status.data?.registered, retry: false });

  const act = <T,>(path: string, ok: string, after?: (r: T) => void) => useMutation({
    mutationFn: () => api.post<T>(path),
    onSuccess: (r) => { toast(ok, "success"); after?.(r); refresh(); },
    onError: (e) => { setConfirm(null); fail(e); },
  });
  const syncNow = useMutation({
    mutationFn: () => api.post<{ blocked?: string; registered?: boolean; last_error?: string | null }>("/api/sync/now"),
    onSuccess: (r) => {
      if (r.blocked) toast("Sync is stopped; see the message at the top.", "warning");
      else if (r.registered === false) toast(r.last_error ? `Not connected: ${r.last_error}` : "Not connected to the sync server yet.", "warning");
      else toast("Sync finished.", "success");
      refresh();
    },
    onError: fail,
  });
  const retry = act<Record<string, unknown>>("/api/sync/retry-failed", "Stuck changes were given another try.", (r) => setResult({ title: "Retry", data: r }));
  const savePairing = useMutation({ mutationFn: () => api.post("/api/sync/pairing", { code: pairing.trim() }), onSuccess: () => { setPairing(""); toast("Pairing code saved. Continue joining.", "success"); refresh(); }, onError: fail });
  const start = act("/api/sync/onboarding/start", "Joining started.");
  const run = act<{ state: string | null; reason: string | null }>("/api/sync/onboarding/run", "Went as far as it can.", (r) => r.reason && toast(r.reason, "warning"));
  const rollback = act("/api/sync/onboarding/rollback", "Joining was undone; the backup was put back.", () => setConfirm(null));
  const ack = useMutation({ mutationFn: (id: number) => api.post(`/api/sync/conflicts/${id}/acknowledge`), onSuccess: refresh, onError: fail });
  const approve = useMutation({ mutationFn: (id: number) => api.post(`/api/sync/merge/${id}/approve`), onSuccess: () => { setConfirm(null); toast("Approved. Sending your data to the cloud.", "success"); refresh(); }, onError: (e) => { setConfirm(null); fail(e); } });
  const cancelMerge = useMutation({ mutationFn: (id: number) => api.post(`/api/sync/merge/${id}/cancel`), onSuccess: () => { setConfirm(null); toast("Merge cancelled.", "warning"); refresh(); }, onError: (e) => { setConfirm(null); fail(e); } });
  const rec = (key: string) => useMutation({ mutationFn: () => api.post<Record<string, unknown>>(`/api/sync/recovery/${key}`), onSuccess: (r) => { setConfirm(null); setResult({ title: `Recovery: ${key}`, data: r }); refresh(); }, onError: (e) => { setConfirm(null); fail(e); } });
  const recAssess = rec("assess"), recVerify = rec("verify"), recConfirm = rec("confirm"), recRestore = rec("server-restore");
  const recIdentity = useMutation({ mutationFn: () => api.post<Record<string, unknown>>("/api/sync/recovery/identity", { device_id: cleanDeviceId(identity) }), onSuccess: (r) => { setConfirm(null); setIdentity(""); setResult({ title: "Recovery: identity", data: r }); refresh(); }, onError: (e) => { setConfirm(null); fail(e); } });
  const check = useMutation({ mutationFn: () => api.post<IntegrityReport>("/api/sync/integrity"), onSuccess: (r) => { setIntegrity(r); refresh(); }, onError: fail });
  const sweep = act<Record<string, unknown>>("/api/sync/consistency/sweep", "Rows missing from the cloud were queued.", (r) => setResult({ title: "Publish missing rows", data: r }));
  const fixCounts = useMutation({ mutationFn: () => api.post<Record<string, unknown>>("/api/sync/consistency/ledger-check?fix=true"), onSuccess: (r) => { setConfirm(null); setResult({ title: "Stock counts from the stock history", data: r }); refresh(); }, onError: (e) => { setConfirm(null); fail(e); } });

  if (!owner) return <p className="text-muted">Only the shop owner can see and manage sync.</p>;
  if (status.isPending) return <div className="text-center text-muted py-5">Loading…</div>;
  if (status.isError) return <div className="alert alert-secondary"><strong>Sync is not turned on for this computer.</strong> {status.error.message}</div>;
  const s = status.data;
  const sum = summarize(s);
  const ob = onboarding.data;
  const joining = !!ob && !!ob.state && ob.state !== "live";
  const canStart = !!ob && !ob.state;
  const mergeNow = merge.data;
  const counts = mergeNow ? mergeCounts(mergeNow) : { risky: 0, conflicts: 0 };

  return (
    <div style={{ maxWidth: 980 }}>
      <div className="d-flex justify-content-between align-items-center mb-2">
        <h5 className="mb-0">Sync</h5>
        <div>
          {(failed.data?.outgoing_count || failed.data?.incoming_count) ? <button type="button" className="btn btn-sm btn-outline-secondary me-2" disabled={retry.isPending} onClick={() => retry.mutate()}>Retry stuck changes</button> : null}
          <button type="button" className="btn btn-sm btn-brand" disabled={syncNow.isPending} onClick={() => syncNow.mutate()}>{syncNow.isPending ? "Syncing…" : "Sync now"}</button>
        </div>
      </div>
      <div className={`alert ${LEVEL_CLASS[sum.level]} py-2`}><strong>{sum.headline}.</strong> {sum.detail}</div>
      {!!s.document_conflicts_pending && <div className="alert alert-warning py-2">{s.document_conflicts_pending} bill correction(s) need reconciliation. Review the current and incoming bills below. Marking a notice as Seen does not settle the correction or its stock.</div>}
      <Rows rows={[
        ["This computer", s.device_code ? `Computer ${s.device_code}` : "—"],
        ["Last sent", ago(s.last_push_at, now)], ["Last received", ago(s.last_pull_at, now)],
        ["Waiting to be sent", String(s.pending_events)], ["Stuck", `${s.parked_events} to send, ${s.inbox_failed} received`],
        ["Edits on two computers", `${s.conflicts_open} to look at`],
        ["Last check against the cloud", s.last_integrity_check ? `${ago(s.last_integrity_check.at, now)}: ${s.last_integrity_check.state}` : "never"],
        ["Housekeeping last ran", ago(s.maintenance_last_at, now)],
      ]} />

      {(joining || canStart) && (
        <Card title="Joining the shop's sync">
          {canStart && <p className="mb-2">This computer is not part of the shop's sync yet. You need the pairing code the owner set up with the installer.</p>}
          {joining && <p className="mb-2">Step: <strong>{ONBOARDING_LABEL[ob!.state!] ?? ob!.state}</strong>{ob!.reason ? <span className="text-muted"> — {ob!.reason}</span> : null}</p>}
          {(canStart || ob?.state === "unpaired" || ob?.state === "paired") && <div className="input-group input-group-sm mb-3">
            <input type="password" className="form-control" autoComplete="off" aria-label="Pairing code" placeholder="Pairing code from the owner" maxLength={64} value={pairing} onChange={e => setPairing(e.target.value)} />
            <button className="btn btn-outline-secondary" disabled={savePairing.isPending || !/^\S{6,64}$/.test(pairing.trim())} onClick={() => savePairing.mutate()}>Save pairing code</button>
          </div>}
          {canStart && <button type="button" className="btn btn-sm btn-brand me-2" disabled={start.isPending} onClick={() => start.mutate()}>Start joining</button>}
          {joining && <button type="button" className="btn btn-sm btn-brand me-2" disabled={run.isPending} onClick={() => run.mutate()}>{run.isPending ? "Working…" : "Continue"}</button>}
          {joining && <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => setConfirm({ title: "Undo joining?", body: "This computer's data is put back exactly as it was before joining (from the backup taken at the start). Anything entered since then on this computer is lost.", label: "Undo joining", danger: true, run: () => rollback.mutate() })}>Undo joining</button>}
        </Card>
      )}

      {mergeNow && mergeNow.state && (
        <Card title="Merge approval" right={<span className="badge text-bg-secondary">{mergeNow.state}</span>}>
          <p className="mb-2">Before this computer's existing data is added to the shop's cloud, check what will be merged: {counts.risky} item{counts.risky === 1 ? "" : "s"} that need a look and {counts.conflicts} that clash with what the shop already has.</p>
          {(["risky", "conflicts"] as const).map((k) => {
            const list = (mergeNow.report?.[k] ?? []) as unknown[];
            return list.length ? <details key={k} className="mb-2"><summary>{k === "risky" ? "Need a look" : "Clashes"} ({list.length})</summary><pre className="small bg-light p-2 mb-0" style={{ maxHeight: 220, overflow: "auto" }}>{list.slice(0, 100).map((x) => JSON.stringify(x)).join("\n")}</pre></details> : null;
          })}
          {canApproveMerge(mergeNow) ? (
            <>
              <button type="button" className="btn btn-sm btn-brand me-2" onClick={() => setConfirm({ title: "Approve the merge?", body: "This computer's data is sent to the shop's cloud and shown on the other computers. It cannot be taken back from the cloud.", label: "Approve", run: () => approve.mutate(mergeNow.id!) })}>Approve</button>
              <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => setConfirm({ title: "Cancel the merge?", body: "Nothing is sent. You can undo joining or start again.", label: "Cancel the merge", run: () => cancelMerge.mutate(mergeNow.id!) })}>Cancel the merge</button>
            </>
          ) : <p className="text-muted small mb-0">{mergeNow.state === "reported" ? "" : "Nothing to approve now."}</p>}
        </Card>
      )}

      {(
        <Card title="Recovery" right={s.recovery.needed ? <span className="badge text-bg-danger">needed</span> : undefined}>
          <p className="mb-2">Use recovery after restoring a backup or reinstalling this same computer. Assess first, verify missing changes, then confirm. A detected recovery keeps billing paused until confirmation.</p>
          <div className="d-flex flex-wrap gap-2 mb-2">
            {RECOVERY_STEPS.map((st) => {
              const m = st.key === "assess" ? recAssess : st.key === "verify" ? recVerify : recConfirm;
              return <button key={st.key} type="button" className={`btn btn-sm ${st.key === "confirm" ? "btn-brand" : "btn-outline-secondary"}`} title={st.help} disabled={m.isPending}
                onClick={() => st.key === "confirm" ? setConfirm({ title: "Confirm recovery?", body: "Only after step 2 showed nothing missing. This computer then bills again and continues the numbering after the recovered documents.", label: "Confirm", run: () => recConfirm.mutate() }) : m.mutate()}>{st.label}</button>;
            })}
          </div>
          <ul className="small text-muted mb-2">{RECOVERY_STEPS.map((st) => <li key={st.key}>{st.label}: {st.help}</li>)}</ul>
          <details><summary className="small">Other recovery actions</summary>
            <div className="mt-2">
              <label className="form-label small" htmlFor="rid">This is the same computer under a new install: its old device id</label>
              <div className="input-group input-group-sm mb-2">
                <input id="rid" className="form-control" placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx" value={identity} onChange={(e) => setIdentity(e.target.value)} />
                <button type="button" className="btn btn-outline-secondary" disabled={!looksLikeUuid(cleanDeviceId(identity)) || recIdentity.isPending}
                  onClick={() => setConfirm({ title: "Take over the old device id?", body: "This computer will act as the computer with that id. Use this only for the same shop computer after a reinstall.", label: "Take over", danger: true, run: () => recIdentity.mutate() })}>Take over</button>
              </div>
              <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => setConfirm({ title: "The cloud server was restored?", body: "Use this only when the sync server itself was restored from an older backup. This computer then sends again what the server lost.", label: "Yes, the server was restored", danger: true, run: () => recRestore.mutate() })}>The cloud server was restored from a backup</button>
            </div>
          </details>
        </Card>
      )}

      <Card title={`Edits made on two computers at once${conflicts.data ? ` (${conflicts.data.open} to look at)` : ""}`}
        right={<div className="form-check form-switch mb-0"><input className="form-check-input" type="checkbox" id="allc" checked={allConflicts} onChange={(e) => setAllConflicts(e.target.checked)} /><label className="form-check-label small" htmlFor="allc">Show seen ones</label></div>}>
        {conflicts.isError ? <span className="text-danger small">{conflicts.error.message}</span> : !conflicts.data?.items.length ? <span className="text-muted">None.</span> : (
          <>
              <p className="small text-muted mb-2">Master-data edits keep both values on record. Conflicting bill corrections keep the current local bill and retain the incoming correction for reconciliation; their stock changes are not applied. Check both counters before correcting a bill. "Seen" only acknowledges this notice; it does not reconcile bills or stock.</p>
            <div className="table-responsive"><table className="table table-sm align-middle mb-0">
              <thead><tr><th>What</th><th>Field</th><th>This computer</th><th>Other computer</th><th>When</th><th /></tr></thead>
              <tbody>{conflicts.data.items.map((c) => (
                  <tr key={c.id}><td>{ENTITY_LABEL[c.entity_type] ?? c.entity_type}</td><td>{c.field === "document" ? "Bill correction" : c.field}</td><td>{c.field === "document" ? "Current bill kept" : c.local_value ?? "—"}</td><td>{c.field === "document" ? "Incoming correction held" : c.remote_value ?? "—"}</td><td>{ago(c.detected_at, now)}</td>
                    <td className="text-end">{c.field === "document" && <button type="button" className="btn btn-sm btn-outline-primary me-2" disabled={reviewBill.isPending} onClick={() => reviewBill.mutate(c.id)}>Review</button>}{c.resolved_at ? <span className="text-muted small">seen</span> : <button type="button" className="btn btn-sm btn-outline-secondary" disabled={ack.isPending} onClick={() => ack.mutate(c.id)}>Seen</button>}</td></tr>
              ))}</tbody></table></div>
          </>
        )}
      </Card>

      {(failed.data?.outgoing_count || failed.data?.incoming_count) ? (
        <Card title="Stuck changes">
          {failed.data.outgoing.length > 0 && <><div className="small text-muted">To send ({failed.data.outgoing_count})</div>
            <ul className="small">{failed.data.outgoing.map((o) => <li key={o.id}>{o.event_type}: {o.reason ?? "unknown reason"}{o.waits_for_server_upgrade ? " (waits for a server update)" : ""}</li>)}</ul></>}
          {failed.data.incoming.length > 0 && <><div className="small text-muted">Received ({failed.data.incoming_count})</div>
            <ul className="small">{failed.data.incoming.map((i) => <li key={i.id}>{i.event_type} [{i.status}]: {i.reason ?? "waiting"}</li>)}</ul></>}
          <div className="small text-muted">"Retry stuck changes" gives them another try. Changes held for the merge approval are not released by it.</div>
        </Card>
      ) : null}

      <Card title="Computers of this shop" right={<button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => void devices.refetch()}>Refresh</button>}>
        {!s.registered ? <span className="text-muted">Available once this computer is connected.</span> : devices.isError ? <span className="text-danger small">{devices.error.message}</span> : !devices.data ? "Loading…" : (
          <div className="table-responsive"><table className="table table-sm align-middle mb-0">
            <thead><tr><th>Computer</th><th>State</th><th>Behind by</th><th>Last seen</th><th>Waiting to send</th><th>App</th></tr></thead>
            <tbody>{orderDevices(devices.data.devices).map((d) => {
              const h = HEALTH_LABEL[d.health] ?? { text: d.health, level: "info" as Level };
              return <tr key={d.device_code}><td>{d.device_code}{d.label ? ` · ${d.label}` : ""}{d.this_device ? " (this one)" : ""}</td><td><span className={`badge text-bg-${h.level === "danger" ? "danger" : h.level === "success" ? "success" : "warning"}`}>{h.text}</span></td>
                <td>{lagText(d)}</td><td>{ago(d.last_seen_at, now)}</td><td>{d.pending_events ?? "—"}</td><td>{d.app_version ?? "—"}</td></tr>;
            })}</tbody></table></div>
        )}
      </Card>

      <Card title="Check against the cloud" right={<button type="button" className="btn btn-sm btn-brand" disabled={check.isPending || !s.registered} onClick={() => check.mutate()}>{check.isPending ? "Checking…" : "Check now"}</button>}>
        <p className="small text-muted mb-2">Compares every list (medicines, customers, sales ...) and the stock history on this computer with the cloud. It only reports; it never changes money or stock.</p>
        {integrity && (() => {
          const r = integritySummary(integrity);
          const bad = Object.entries(integrity.entities).filter(([, v]) => !v.match);
          return (
            <>
              <div className={`alert ${LEVEL_CLASS[r.level]} py-2`}><strong>{r.headline}.</strong> {r.detail}</div>
              {bad.length > 0 && <table className="table table-sm"><thead><tr><th>List</th><th>This computer</th><th>Cloud</th><th>Only here</th><th>Only in the cloud</th></tr></thead>
                <tbody>{bad.map(([k, v]) => <tr key={k}><td>{ENTITY_LABEL[k] ?? k}</td><td>{v.local}</td><td>{v.cloud}</td><td>{v.only_local_count ?? 0}</td><td>{v.only_cloud_count ?? 0}</td></tr>)}</tbody></table>}
              {integrity.ledger.differences.length > 0 && <table className="table table-sm"><thead><tr><th>Medicine</th><th>Cloud stock history</th><th>This computer's history</th><th>This computer's count</th></tr></thead>
                <tbody>{integrity.ledger.differences.map((d) => <tr key={d.product_uuid}><td>{d.name ?? d.product_uuid}</td><td>{d.cloud_ledger}</td><td>{d.local_ledger}</td><td>{d.local_counter ?? "—"}</td></tr>)}</tbody></table>}
              {integrity.counters.mismatches.length > 0 && <div className="small mb-2">Stock counts that differ from this computer's own stock history: {integrity.counters.mismatches.map((m) => `${m.name ?? m.product_uuid} (${m.local_counter} vs ${m.local_ledger})`).join(", ")}</div>}
              {integrity.notes.map((n) => <div key={n} className="small text-muted">{n}</div>)}
              <div className="mt-2 d-flex flex-wrap gap-2">
                {bad.some(([, v]) => (v.only_local_count ?? 0) > 0) && <button type="button" className="btn btn-sm btn-outline-secondary" disabled={sweep.isPending} onClick={() => sweep.mutate()}>Send rows the cloud is missing</button>}
                {integrity.counters.mismatch_count > 0 && <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => setConfirm({ title: "Set stock counts from the stock history?", body: "Each stock count that differs is set to what this computer's own stock history adds up to. Check the list first: this changes stock numbers.", label: "Set the counts", danger: true, run: () => fixCounts.mutate() })}>Set stock counts from the stock history</button>}
              </div>
            </>
          );
        })()}
      </Card>

      {review && (
        <Modal title="Review bill correction" onClose={() => setReview(null)} footer={<button type="button" className="btn btn-secondary" onClick={() => setReview(null)}>Close</button>}>
          <p className="alert alert-warning py-2">The incoming correction was not applied. Reconcile this bill and its stock on both computers before making further corrections. This screen does not change either bill.</p>
          <div className="row g-3">{([["This computer", review.current], [review.device, review.incoming]] as const).map(([title, bill]) => <div className="col-md-6" key={title}>
            <h6>{title}</h6><p className="small mb-2">{bill.invoice || "Bill"}{bill.customer ? ` · ${bill.customer}` : ""}<br />Total: {bill.total == null ? "—" : `₹${Number(bill.total).toFixed(2)}`}</p>
            <table className="table table-sm"><thead><tr><th>Product</th><th className="text-end">Quantity</th></tr></thead><tbody>{bill.lines.map((line, i) => <tr key={i}><td>{line.name}</td><td className="text-end">{line.quantity}{line.free ? ` + ${line.free} free` : ""}</td></tr>)}</tbody></table>
          </div>)}</div>
        </Modal>
      )}
      {result && (
        <Modal title={result.title} onClose={() => setResult(null)} footer={<button type="button" className="btn btn-secondary" onClick={() => setResult(null)}>Close</button>}>
          <Rows rows={resultRows(result.data)} />
        </Modal>
      )}
      {confirm && (
        <Modal title={confirm.title} onClose={() => setConfirm(null)} footer={<>
          <button type="button" className="btn btn-secondary" onClick={() => setConfirm(null)}>Cancel</button>
          <button type="button" className={`btn ${confirm.danger ? "btn-danger" : "btn-brand"}`} onClick={confirm.run}>{confirm.label}</button>
        </>}>{confirm.body}</Modal>
      )}
    </div>
  );
}
