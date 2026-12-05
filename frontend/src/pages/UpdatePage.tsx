import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { describeResult, releaseNotes, versionLine, type UpdateResult } from "../lib/update";

// Desktop bundle only (S6b). Shows the result of the last update run by the Medverse updater (owner only). It never starts an update itself.
function when(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

export default function UpdatePage() {
  const q = useQuery<UpdateResult, Error>({ queryKey: ["update", "last-result"], queryFn: () => api.get<UpdateResult>("/api/update/last-result") });
  if (q.isLoading) return <div className="p-3">Loading…</div>;
  if (q.isError) return <div className="alert alert-danger m-3">Could not read the update result. {q.error.message}</div>;
  const r = q.data;
  const d = describeResult(r);
  return (
    <div className="p-3" style={{ maxWidth: 720 }}>
      <h2 className="h4">Updates</h2>
      <div className={`alert alert-${d.tone}`} role="status">
        <strong>{d.title}</strong>
        {d.hint && <div>{d.hint}</div>}
      </div>
      {r?.available && (
        <div className="alert alert-info" role="status">
          <strong>Version {r.available.version} is available.</strong>
          <div>Close all bills, then open "Check for updates" from the Windows Start menu. Medverse will show what is new, ask you, back up your data and update; if anything goes wrong it puts the old version back.</div>
          {releaseNotes(r) && <div className="mt-2" style={{ whiteSpace: "pre-wrap" }}>{releaseNotes(r)}</div>}
          {r.available.checked_at && <div className="small text-muted mt-1">Checked {when(r.available.checked_at)}</div>}
        </div>
      )}
      {r && r.state !== "none" && (
        <dl className="row">
          <dt className="col-sm-4">Versions</dt><dd className="col-sm-8">{versionLine(r) || "—"}</dd>
          <dt className="col-sm-4">Started</dt><dd className="col-sm-8">{when(r.started_at)}</dd>
          <dt className="col-sm-4">Finished</dt><dd className="col-sm-8">{when(r.finished_at)}</dd>
          {r.message && (<><dt className="col-sm-4">Details</dt><dd className="col-sm-8">{r.message}</dd></>)}
          {r.log_file && (<><dt className="col-sm-4">Log file</dt><dd className="col-sm-8"><code>{r.log_file}</code></dd></>)}
        </dl>
      )}
      <p className="text-muted small">Updates are run by the Medverse updater (Start menu). Your data and settings are never replaced by an update.</p>
    </div>
  );
}
