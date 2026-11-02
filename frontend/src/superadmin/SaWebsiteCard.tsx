import { Fragment, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, errorMessage, uploadFile } from "../lib/api";
import { fmtDT } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import { useToast } from "../ui/Toast";
import { confirmAction, useSaAction } from "./saHooks";
import { SA_BASE } from "./saTypes";

// Super Admin: Custom Website Manager for ONE client (backend: routers/website_manager.py).
// FRONTEND PACKAGES ONLY - upload / inspect / version a custom frontend ZIP. Products, prices, stock, offers, orders and payments are
// managed in the client's existing ShivBilling admin panel and read by the custom site through /api/storefront/public/*.
// Release 1 (routers/website_publish.py): a validated STATIC site is processed by the background worker ("Process"), then PUBLISHED, VERIFIED and, if needed,
// rolled back or unpublished. Publishing is separate from "Select" (= the design the admin intends). The built-in storefront is the fallback at every step.
// A site is only called live after "Verify" has probed the real serving path; until then the card says "Published, not verified".
// React-first static hosting: supported = React + Vite (built on the server, the output folder is published) and plain HTML/CSS/JS. Next.js is refused.
interface Version {
  id: number;
  version_no: number;
  label: string;
  original_filename: string;
  size_bytes: number;
  detected_type: string;
  status: "validated" | "rejected";
  deployment_status: string;
  is_current: boolean;
  uploaded_by: string | null;
  created_at: string | null;
  error_count: number;
  warning_count: number;
  file_count: number;
  build_status?: "not_built" | "queued" | "building" | "ready" | "failed" | "build_unavailable";
  build_error?: string | null;
  build_files?: number;
  is_live?: boolean;
  framework_label?: string;
  deployment_label?: string;
  supported?: boolean;
  unsupported_reason?: string;
  manifest?: Manifest;
  has_build_log?: boolean;
  env_stale?: boolean;
  build_finished_at?: string | null;
  report?: { errors: string[]; warnings: string[]; entry: string | null; total_bytes: number; uses_public_api: boolean; external_hosts: string[] };
}
interface Manifest {
  framework?: string;
  react_version?: string | null;
  vite_version?: string | null;
  router?: string | null;
  package_manager?: string;
  lockfile?: string | null;
  reproducible_install?: boolean;
  install_command?: string[];
  build_command?: string | null;
  output_dir?: string;
  node_requirement?: string | null;
  needs_build?: boolean;
  detected_because?: string;
}
interface EnvState {
  variables: Record<string, string>;
  max_variables: number;
  note: string;
}
interface Overview {
  versions: Version[];
  current_version_id: number | null;
  deployment: { available: boolean; note: string };
  storefront: { exists: boolean; status: string | null; slug: string | null; active_hostnames: string[] };
  limits: { max_zip_mb: number; max_files: number; max_unpacked_mb: number; max_stored_versions: number };
  supported_formats: string[];
  unsupported_formats?: string[];
  unsupported_message?: string;
  last_successful_build?: { version_no: number; finished_at: string } | null;
  env?: EnvState;
  publication?: Publication;
  history?: HistoryRow[];
}
interface Publication {
  live_version_id: number | null;
  live_version_no: number | null;
  revision: number | null;
  published_at: string | null;
  published_by: string | null;
  verified: boolean;
  verified_at: string | null;
  serving_enabled: boolean;
  rollback_target_id: number | null;
}
interface HistoryRow {
  id: number;
  action: string;
  from_version_no: number | null;
  to_version_no: number | null;
  actor: string | null;
  reason: string;
  detail: string;
  created_at: string | null;
}
interface VerifyResult {
  verified: boolean;
  host: string;
  checks: { name: string; ok: boolean; detail: string }[];
  message?: string;
}
type Msg = { message?: string };

// Fallback only: the server sends framework_label / deployment_label for every version (including legacy Next.js rows, which are "Not supported").
const TYPE_LABEL: Record<string, string> = {
  built_static: "Built static output",
  static_site: "HTML / CSS / JS site",
  react_vite_source: "React + Vite",
  unknown: "Unknown",
};
const NEXT_MESSAGE = "Next.js projects are currently not supported. Please upload a React + Vite project or a plain HTML/CSS/JavaScript website.";
const envToText = (vars: Record<string, string>) => Object.entries(vars).map(([k, v]) => `${k}=${v}`).join("\n");
const BUILD_LABEL: Record<string, string> = {
  not_built: "Not processed",
  queued: "Queued…",
  building: "Processing…",
  ready: "Ready",
  failed: "Processing failed",
  build_unavailable: "Needs a build",
};
const mb = (n: number) => (n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

export default function SaWebsiteCard({ clientId }: { clientId: number }) {
  const base = `${SA_BASE}/clients/${clientId}/website`;
  const key = ["sa", "client", String(clientId), "website"];
  const toast = useToast();
  const queryClient = useQueryClient();
  const { busy, run } = useSaAction();
  const q = useQuery({
    queryKey: key,
    queryFn: () => api.get<Overview>(base),
    // while the worker is processing a ZIP, refresh every few seconds
    refetchInterval: (query) => (query.state.data?.versions.some((x) => x.build_status === "queued" || x.build_status === "building") ? 3000 : false),
  });
  useToastOnError(q);
  const fileRef = useRef<HTMLInputElement>(null);
  const [label, setLabel] = useState("");
  const [uploading, setUploading] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const [detail, setDetail] = useState<Record<number, Version>>({});
  const [probe, setProbe] = useState<VerifyResult | null>(null);
  const [logs, setLogs] = useState<Record<number, string>>({});
  const [envText, setEnvText] = useState<string | null>(null);

  if (!q.data) return <div className="card p-3 mb-3 text-muted">Loading website manager…</div>;
  const { versions, limits, deployment, storefront } = q.data;
  const pub = q.data.publication;
  const history = q.data.history ?? [];
  const liveId = pub?.live_version_id ?? null;

  const publish = (v: Version) => {
    if (!confirmAction(`Publish v${v.version_no}? Customers of this shop's address will see this site instead of the built-in storefront${liveId ? " (the current live version is replaced; you can roll back)" : ""}.`)) return;
    const reason = window.prompt("Reason (optional)", "") ?? "";
    void run(() => api.post<Msg>(`${base}/publish`, { version_id: v.id, expected_live_version_id: liveId, reason }), () => setProbe(null));
  };
  const rollback = () => {
    if (!confirmAction("Roll back to the previously published version?")) return;
    const reason = window.prompt("Reason (optional)", "") ?? "";
    void run(() => api.post<Msg>(`${base}/rollback`, { expected_live_version_id: liveId, reason }), () => setProbe(null));
  };
  const unpublish = () => {
    if (!confirmAction("Unpublish? This shop will show the built-in storefront again.")) return;
    const reason = window.prompt("Reason (optional)", "") ?? "";
    void run(() => api.post<Msg>(`${base}/unpublish`, { expected_live_version_id: liveId, reason }), () => setProbe(null));
  };
  const verify = () =>
    void run(async () => {
      const r = await api.post<VerifyResult>(`${base}/verify`);
      setProbe(r);
      return { message: r.verified ? "Verified: the site is being served on the real address." : "Verification FAILED - see the checks below." };
    });

  const upload = async () => {
    const file = fileRef.current?.files?.[0];
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".zip")) {
      toast("Choose a .zip file.", "error");
      return;
    }
    if (file.size > limits.max_zip_mb * 1024 * 1024) {
      toast(`The ZIP is larger than ${limits.max_zip_mb} MB.`, "error");
      return;
    }
    setUploading(true);
    try {
      const res = await uploadFile<{ message?: string; version: Version }>(`${base}/versions?filename=${encodeURIComponent(file.name)}&label=${encodeURIComponent(label.trim())}`, file);
      if (res.message) toast(res.message, "success");
      setLabel("");
      if (fileRef.current) fileRef.current.value = "";
      setOpen(res.version.id);
      setDetail((d) => ({ ...d, [res.version.id]: res.version }));
    } catch (err) {
      toast(errorMessage(err), "error");
      const v = err instanceof ApiError ? (err.body as { version?: Version } | null)?.version : undefined;
      if (v) {
        setOpen(v.id);
        setDetail((d) => ({ ...d, [v.id]: v }));
      }
    } finally {
      setUploading(false);
      await queryClient.invalidateQueries({ queryKey: key });
    }
  };

  const showLog = async (v: Version) => {
    try {
      const r = await api.get<{ log: string; error: string | null }>(`${base}/versions/${v.id}/build-log`);
      setLogs((l) => ({ ...l, [v.id]: r.log || r.error || "(no output was recorded)" }));
    } catch (err) {
      toast(errorMessage(err), "error");
    }
  };

  const saveEnv = () => {
    const variables: Record<string, string> = {};
    for (const line of (envText ?? "").split("\n")) {
      const t = line.trim();
      if (!t) continue;
      const i = t.indexOf("=");
      if (i < 1) {
        toast(`Line "${t.slice(0, 40)}" must look like VITE_NAME=value.`, "error");
        return;
      }
      variables[t.slice(0, i).trim()] = t.slice(i + 1).trim();
    }
    void run(() => api.put<Msg>(`${base}/env`, { variables }), () => setEnvText(null));
  };

  const toggle = async (v: Version) => {
    if (open === v.id) {
      setOpen(null);
      return;
    }
    setOpen(v.id);
    if (!detail[v.id]) {
      try {
        const r = await api.get<{ version: Version }>(`${base}/versions/${v.id}`);
        setDetail((d) => ({ ...d, [v.id]: r.version }));
      } catch (err) {
        toast(errorMessage(err), "error");
      }
    }
  };

  return (
    <div className="card p-3 mb-3">
      <div className="d-flex flex-wrap align-items-center gap-2 mb-1">
        <h6 className="fw-bold mb-0">Custom website (frontend only)</h6>
        {!deployment.available ? (
          <span className="badge text-bg-secondary">Serving switched off on this server</span>
        ) : liveId === null ? (
          <span className="badge text-bg-warning">Not published - built-in storefront shown</span>
        ) : pub?.verified ? (
          <span className="badge text-bg-success">Live (verified) v{pub.live_version_no}</span>
        ) : (
          <span className="badge text-bg-warning">Published v{pub?.live_version_no}, NOT verified</span>
        )}
      </div>
      <div className="small text-muted mb-2">
        Upload a custom frontend for this client. Products, prices, stock, offers, orders and payments stay in the client&apos;s ShivBilling admin panel; the site
        reads them live from the ShivBilling API. {deployment.note}
        {storefront.exists && (
          <>
            {" "}Existing Website Builder storefront: <strong>{storefront.status}</strong>
            {storefront.active_hostnames.length > 0 && <> ({storefront.active_hostnames.join(", ")})</>}.
          </>
        )}
      </div>

      {liveId !== null && pub && (
        <div className="border rounded p-2 mb-3 small">
          <div className="d-flex flex-wrap align-items-center gap-2">
            <span>
              <strong>Published: v{pub.live_version_no}</strong> (revision {pub.revision}) · {fmtDT(pub.published_at)}{pub.published_by ? ` · ${pub.published_by}` : ""}
              {pub.verified ? <> · verified {fmtDT(pub.verified_at)}</> : <> · <span className="text-danger">not verified - do not treat as live yet</span></>}
            </span>
            <span className="ms-auto text-nowrap">
              <button type="button" className="btn btn-sm btn-outline-success me-1" disabled={busy} onClick={verify}>Verify</button>
              <button type="button" className="btn btn-sm btn-outline-warning me-1" disabled={busy || pub.rollback_target_id === null} onClick={rollback}
                title={pub.rollback_target_id === null ? "No earlier published version" : "Switch back to the previous published version"}>Roll back</button>
              <button type="button" className="btn btn-sm btn-outline-danger" disabled={busy} onClick={unpublish}>Unpublish</button>
            </span>
          </div>
          {probe && (
            <ul className="mb-0 mt-2">
              {probe.checks.map((c) => <li key={c.name} className={c.ok ? "text-success" : "text-danger"}>{c.ok ? "✔" : "✘"} {c.name}: {c.detail}</li>)}
            </ul>
          )}
        </div>
      )}

      <div className="d-flex flex-wrap gap-2 align-items-end mb-1">
        <div>
          <label className="form-label small mb-0">ZIP file</label>
          <input ref={fileRef} type="file" accept=".zip,application/zip" className="form-control form-control-sm" disabled={uploading} />
        </div>
        <div>
          <label className="form-label small mb-0">Label (optional)</label>
          <input className="form-control form-control-sm" maxLength={120} value={label} onChange={(e) => setLabel(e.target.value)} placeholder="e.g. Diwali design" disabled={uploading} />
        </div>
        <button type="button" className="btn btn-sm btn-dark" disabled={uploading || busy} onClick={() => void upload()}>
          {uploading ? "Checking…" : "Upload & validate"}
        </button>
      </div>
      <div className="small mb-1">
        <span className="text-success fw-semibold">Supported:</span> {q.data.supported_formats.join(" · ")}.
      </div>
      <div className="small mb-1">
        <span className="text-danger fw-semibold">Not supported:</span> {(q.data.unsupported_formats ?? ["Next.js"]).join(" · ")}. {q.data.unsupported_message ?? NEXT_MESSAGE}
      </div>
      <div className="small text-muted mb-3">
        Max {limits.max_zip_mb} MB, {limits.max_files} files, {limits.max_unpacked_mb} MB unpacked. The ZIP is inspected, never run on the application server. A refused upload (or a failed
        build) does not change the current version or the published website.
        {q.data.last_successful_build && <> Last successful build: <strong>v{q.data.last_successful_build.version_no}</strong> · {fmtDT(q.data.last_successful_build.finished_at)}.</>}
      </div>

      {versions.length === 0 ? (
        <div className="text-muted small">No versions uploaded yet.</div>
      ) : (
        <div className="table-responsive">
          <table className="table table-sm align-middle mb-0">
            <thead>
              <tr><th>Version</th><th>File</th><th>Type</th><th>Result</th><th>Uploaded</th><th /></tr>
            </thead>
            <tbody>
              {versions.map((v) => {
                const d = detail[v.id];
                return (
                  <Fragment key={v.id}>
                    <tr className={v.status === "rejected" ? "text-muted" : ""}>
                      <td>
                        <strong>v{v.version_no}</strong>
                        {v.label && <span className="text-muted small"> · {v.label}</span>}
                        {v.is_current && <span className="badge text-bg-primary ms-1">Selected</span>}
                        {v.is_live && <span className="badge text-bg-success ms-1">Published</span>}
                        {!v.is_live && v.deployment_status === "previous" && <span className="badge text-bg-light text-dark ms-1">Previously published</span>}
                      </td>
                      <td className="small">{v.original_filename} <span className="text-muted">({mb(v.size_bytes)})</span></td>
                      <td className="small">
                        {v.supported === false ? (
                          <><strong>{v.framework_label ?? "Next.js"}</strong> <span className="badge text-bg-danger ms-1">Not supported</span></>
                        ) : v.status === "validated" ? (
                          <><strong>{v.framework_label ?? TYPE_LABEL[v.detected_type] ?? v.detected_type}</strong>{v.deployment_label && <div className="text-muted">{v.deployment_label}</div>}</>
                        ) : "—"}
                      </td>
                      <td>
                        {v.status === "validated" ? <span className="badge text-bg-success">Validated</span> : <span className="badge text-bg-danger">Refused</span>}
                        {v.status === "validated" && v.build_status && (
                          <span className={`badge ms-1 ${v.build_status === "ready" ? "text-bg-info" : v.build_status === "failed" ? "text-bg-danger" : "text-bg-secondary"}`}
                            title={v.build_error ?? ""}>{BUILD_LABEL[v.build_status] ?? v.build_status}</span>
                        )}
                        {v.warning_count > 0 && <span className="badge text-bg-warning ms-1">{v.warning_count} warning{v.warning_count > 1 ? "s" : ""}</span>}
                      </td>
                      <td className="small">{fmtDT(v.created_at)}{v.uploaded_by ? ` · ${v.uploaded_by}` : ""}</td>
                      <td className="text-end text-nowrap">
                        <button type="button" className="btn btn-sm btn-outline-secondary me-1" onClick={() => void toggle(v)}>{open === v.id ? "Hide" : "Report"}</button>
                        {v.status === "validated" && (
                          <>
                            <a className="btn btn-sm btn-outline-secondary me-1" href={`${base}/versions/${v.id}/download`}>Download</a>
                            {v.supported !== false && ["built_static", "static_site", "react_vite_source"].includes(v.detected_type) && (v.build_status === "not_built" || v.build_status === "failed" || v.build_status === "build_unavailable") && (
                              <button type="button" className="btn btn-sm btn-outline-info me-1" disabled={busy}
                                onClick={() => void run(() => api.post<Msg>(`${base}/versions/${v.id}/build`))}>{v.detected_type === "react_vite_source" ? "Build & process" : "Process"}</button>
                            )}
                            {v.build_status === "ready" && !v.is_live && (
                              <button type="button" className="btn btn-sm btn-success me-1" disabled={busy} onClick={() => publish(v)}>Publish</button>
                            )}
                            {!v.is_current && (
                              <button type="button" className="btn btn-sm btn-outline-primary me-1" disabled={busy}
                                onClick={() => confirmAction(`Record v${v.version_no} as the selected design version? Nothing is published by this.`) && void run(() => api.post<Msg>(`${base}/versions/${v.id}/select`))}>
                                Select
                              </button>
                            )}
                          </>
                        )}
                        {!v.is_current && !v.is_live && (
                          <button type="button" className="btn btn-sm btn-outline-danger" disabled={busy}
                            onClick={() => confirmAction(`Delete version ${v.version_no}?`) && void run(() => api.delete<Msg>(`${base}/versions/${v.id}`))}>
                            Delete
                          </button>
                        )}
                      </td>
                    </tr>
                    {open === v.id && (
                      <tr>
                        <td colSpan={6} className="bg-light small">
                          {!d?.report ? (
                            "Loading report…"
                          ) : (
                            <>
                              <div className="mb-1">
                                {d.report.entry ? <>Entry: <code>{d.report.entry}</code> · </> : null}
                                {d.file_count} files · {mb(d.report.total_bytes)} unpacked · uses ShivBilling API: {d.report.uses_public_api ? "yes" : "no"}
                              </div>
                              {d.manifest && d.supported !== false && (
                                <div className="mb-1">
                                  <strong>{d.framework_label}</strong> · {d.deployment_label}
                                  {d.manifest.react_version && <> · React {d.manifest.react_version}</>}
                                  {d.manifest.vite_version && <> · Vite {d.manifest.vite_version}</>}
                                  {d.manifest.router && <> · router: {d.manifest.router}</>}
                                  {d.manifest.needs_build && (
                                    <div>
                                      Package manager: <code>{d.manifest.package_manager}</code> ({d.manifest.reproducible_install ? `reproducible install from ${d.manifest.lockfile}` : "no lockfile - not reproducible"})
                                      {" "}· install: <code>{(d.manifest.install_command ?? []).join(" ")}</code> · build: <code>{d.manifest.build_command}</code> → <code>{d.manifest.output_dir}/</code>
                                      {d.manifest.node_requirement && <> · Node {d.manifest.node_requirement}</>}
                                    </div>
                                  )}
                                </div>
                              )}
                              {(d.supported === false || v.supported === false) && (
                                <div className="alert alert-danger py-1 px-2 mb-1">{d.unsupported_reason ?? NEXT_MESSAGE}</div>
                              )}
                              {v.env_stale && <div className="alert alert-warning py-1 px-2 mb-1">The build variables changed after this version was built. Build it again to apply them.</div>}
                              {d.report.errors.length > 0 && (
                                <ul className="text-danger mb-1">{d.report.errors.map((e) => <li key={e}>{e}</li>)}</ul>
                              )}
                              {d.report.warnings.length > 0 && (
                                <ul className="mb-0">{d.report.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
                              )}
                              {d.report.errors.length === 0 && d.report.warnings.length === 0 && <div className="text-success">No problems found.</div>}
                              {v.build_status === "failed" && v.build_error && <div className="text-danger mt-1">Processing: {v.build_error}</div>}
                              {v.has_build_log && (
                                <div className="mt-1">
                                  <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => void showLog(v)}>Build log</button>
                                  {v.build_finished_at && <span className="text-muted ms-2">finished {fmtDT(v.build_finished_at)}</span>}
                                  {logs[v.id] && <pre className="bg-dark text-light p-2 mt-1 mb-0" style={{ maxHeight: 260, overflow: "auto", whiteSpace: "pre-wrap" }}>{logs[v.id]}</pre>}
                                </div>
                              )}
                            </>
                          )}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {q.data.env && (
        <details className="mt-3">
          <summary className="small fw-semibold">Build variables (VITE_*) · {Object.keys(q.data.env.variables).length}</summary>
          <div className="small text-danger mb-1">{q.data.env.note}</div>
          <textarea className="form-control form-control-sm font-monospace" rows={4} placeholder="VITE_SHOP_NAME=My Pharmacy"
            value={envText ?? envToText(q.data.env.variables)} onChange={(e) => setEnvText(e.target.value)} />
          <button type="button" className="btn btn-sm btn-outline-primary mt-1" disabled={busy || envText === null} onClick={saveEnv}>Save variables</button>
        </details>
      )}

      {history.length > 0 && (
        <details className="mt-3">
          <summary className="small fw-semibold">Publish history ({history.length})</summary>
          <table className="table table-sm small mb-0">
            <thead><tr><th>When</th><th>Action</th><th>Change</th><th>By</th><th>Note</th></tr></thead>
            <tbody>
              {history.map((h) => (
                <tr key={h.id}>
                  <td>{fmtDT(h.created_at)}</td>
                  <td>{h.action.replace("_", " ")}</td>
                  <td>{h.from_version_no ? `v${h.from_version_no}` : "-"} → {h.to_version_no ? `v${h.to_version_no}` : "built-in"}</td>
                  <td>{h.actor}</td>
                  <td>{h.reason || h.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </div>
  );
}
