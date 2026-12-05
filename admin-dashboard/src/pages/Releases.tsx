import { useState } from "react";
import { Loaded, Msg, useLoad } from "../ui";
import { post } from "../lib/api";
import { bytes, canWrite, fmtDate, manifestProblem, shortHash } from "../lib/format";

interface Rel { id: string; version: string; channel: string; min_supported_version: string; db_schema_revision: string; notes: string; installer_sha256: string; installer_size: number; released_at: string; signed_by_kid: string; registered_by: string }

export default function Releases({ role }: { role: string }) {
  const st = useLoad<{ items: Rel[]; note: string }>("/releases");
  const [text, setText] = useState(""), [msg, setMsg] = useState<{ k: "ok" | "error"; t: string } | null>(null);
  async function register(e: React.FormEvent) {
    e.preventDefault();
    const problem = manifestProblem(text);
    if (problem) { setMsg({ k: "error", t: problem }); return; }
    try { const r = await post<Rel>("/releases", { manifest: text.trim() }); setMsg({ k: "ok", t: `Version ${r.version} (${r.channel}) registered. Its signature was checked against the update public key.` }); setText(""); st.reload(); } catch (x) { setMsg({ k: "error", t: (x as Error).message }); }
  }
  return (
    <>
      <h2>Releases</h2>
      <div className="card"><Loaded state={st}>{(d) => (
        <>
          <p className="muted small">{d.note} This list is a register for the dashboard (which computers are behind); customers get updates from the download server, not from here.</p>
          <table><thead><tr><th>Version</th><th>Channel</th><th>Minimum supported</th><th>Released</th><th>Installer</th><th>Signed by</th></tr></thead>
            <tbody>{d.items.map((r) => (
              <tr key={r.id}><td><b>{r.version}</b><br /><span className="muted small" style={{ whiteSpace: "pre-wrap" }}>{r.notes}</span></td><td>{r.channel}</td><td>{r.min_supported_version}</td><td>{fmtDate(r.released_at)}</td>
                <td title={r.installer_sha256}>{bytes(r.installer_size)}<br /><span className="muted small">{shortHash(r.installer_sha256)}</span></td><td>{r.signed_by_kid}<br /><span className="muted small">registered by {r.registered_by}</span></td></tr>))}</tbody></table>
          {d.items.length === 0 && <p className="muted">No release registered yet. Every computer then shows as up to date.</p>}
        </>
      )}</Loaded></div>
      {canWrite(role, "owner") ? (
        <form className="card" onSubmit={register}>
          <h3>Register a release</h3>
          <p className="muted small">Paste the signed <code>manifest.json</code> of the release (from <code>releases/v&lt;version&gt;/manifest.json</code> in the release folder). The server checks the signature; it cannot sign, upload or move a channel. To promote a release use the release tool on the release PC.</p>
          {msg && <Msg kind={msg.k}>{msg.t}</Msg>}
          <textarea rows={8} style={{ width: "100%" }} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} aria-label="manifest.json" />
          <div className="row"><button disabled={!text.trim()}>Register</button></div>
        </form>
      ) : <p className="muted small">Only an owner can register a release.</p>}
    </>
  );
}
