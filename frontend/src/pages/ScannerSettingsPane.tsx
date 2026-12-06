import { useEffect, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import type { ScannerConfig, ScannerDeviceItem } from "../lib/scannerTypes";
import { useToast } from "../ui/Toast";

interface AuditEntry {
  id: number;
  action: string;
  detail: string | null;
  device_id: string | null;
  session_id: string | null;
  ip_address: string | null;
  created_at: string | null;
}

export default function ScannerSettingsPane() {
  const { can } = useAuth();
  const toast = useToast();
  const canEdit = can("settings.edit");

  const [cfg, setCfg] = useState<ScannerConfig | null>(null);
  const [availModules, setAvailModules] = useState<string[]>([]);
  const [availFormats, setAvailFormats] = useState<string[]>([]);
  const [devices, setDevices] = useState<ScannerDeviceItem[]>([]);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [saving, setSaving] = useState(false);
  const [subTab, setSubTab] = useState<"config" | "devices" | "audit">("config");

  async function loadAll() {
    try {
      const [sRes, dRes] = await Promise.all([
        api.get<{ settings: ScannerConfig; available_modules: string[]; available_formats: string[] }>("/api/scanner/settings"),
        api.get<{ devices: ScannerDeviceItem[] }>("/api/scanner/devices"),
      ]);
      setCfg(sRes.settings);
      setAvailModules(sRes.available_modules);
      setAvailFormats(sRes.available_formats);
      setDevices(dRes.devices);
      if (can("settings.view")) {
        const aRes = await api.get<{ logs: AuditEntry[] }>("/api/scanner/audit");
        setAudit(aRes.logs);
      }
    } catch (err) {
      toast(errorMessage(err), "error");
    }
  }

  useEffect(() => {
    void loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleSave() {
    if (!cfg) return;
    setSaving(true);
    try {
      const res = await api.post<{ settings: ScannerConfig }>("/api/scanner/settings", { ...cfg });
      setCfg(res.settings);
      toast("Mobile scanner settings saved.", "success");
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setSaving(false);
    }
  }

  async function revokeDevice(id: string) {
    try {
      await api.delete(`/api/scanner/devices/${encodeURIComponent(id)}`);
      toast("Scanner device revoked.", "info");
      void loadAll();
    } catch (err) {
      toast(errorMessage(err), "error");
    }
  }

  function toggleArrayItem(arr: string[], item: string): string[] {
    return arr.includes(item) ? arr.filter((x) => x !== item) : [...arr, item];
  }

  if (!cfg) {
    return <div className="text-muted small py-3">Loading scanner settings…</div>;
  }

  return (
    <div>
      <div className="btn-group btn-group-sm mb-3">
        <button type="button" className={`btn ${subTab === "config" ? "btn-brand" : "btn-outline-secondary"}`} onClick={() => setSubTab("config")}>
          Configuration
        </button>
        <button type="button" className={`btn ${subTab === "devices" ? "btn-brand" : "btn-outline-secondary"}`} onClick={() => setSubTab("devices")}>
          Paired Devices ({devices.filter((d) => !d.is_revoked).length})
        </button>
        <button type="button" className={`btn ${subTab === "audit" ? "btn-brand" : "btn-outline-secondary"}`} onClick={() => setSubTab("audit")}>
          Audit History
        </button>
      </div>

      {subTab === "config" && (
        <div className="small">
          <div className="row g-2 mb-3">
            {(
              [
                ["mobile_scanner_enabled", "Enable Mobile Scanner"],
                ["wifi_lan_enabled", "Wi-Fi / LAN Scanning"],
                ["usb_tethering_enabled", "USB Type-C Tethering"],
                ["cloud_remote_enabled", "Cloud Remote Scanning"],
                ["direct_mobile_billing_enabled", "Direct Mobile Billing"],
                ["auto_increment_qty", "Auto-Increment Quantity on Re-Scan"],
                ["continuous_mode_default", "Continuous Scanning Mode Default"],
                ["sound_feedback_default", "Sound Feedback Default"],
                ["vibration_feedback_default", "Vibration Feedback Default"],
                ["allow_unknown_barcode_mapping", "Allow Unknown Barcode Mapping"],
              ] as const
            ).map(([key, label]) => (
              <div className="col-md-6" key={key}>
                <label className="form-check form-switch">
                  <input
                    className="form-check-input"
                    type="checkbox"
                    disabled={!canEdit}
                    checked={Boolean(cfg[key])}
                    onChange={(e) => setCfg({ ...cfg, [key]: e.target.checked })}
                  />
                  <span className="form-check-label">{label}</span>
                </label>
              </div>
            ))}
          </div>

          <div className="row g-2 mb-3">
            <div className="col-6 col-md-4">
              <label className="form-label mb-1">Max Devices / Counter</label>
              <input
                type="number"
                className="form-control form-control-sm"
                disabled={!canEdit}
                value={cfg.max_devices_per_counter}
                onChange={(e) => setCfg({ ...cfg, max_devices_per_counter: Number(e.target.value) || 1 })}
              />
            </div>
            <div className="col-6 col-md-4">
              <label className="form-label mb-1">Max Devices / Store</label>
              <input
                type="number"
                className="form-control form-control-sm"
                disabled={!canEdit}
                value={cfg.max_devices_per_store}
                onChange={(e) => setCfg({ ...cfg, max_devices_per_store: Number(e.target.value) || 1 })}
              />
            </div>
            <div className="col-6 col-md-4">
              <label className="form-label mb-1">Pairing Expiry (sec)</label>
              <input
                type="number"
                className="form-control form-control-sm"
                disabled={!canEdit}
                value={cfg.pairing_expiry_seconds}
                onChange={(e) => setCfg({ ...cfg, pairing_expiry_seconds: Number(e.target.value) || 300 })}
              />
            </div>
            <div className="col-6 col-md-4">
              <label className="form-label mb-1">Inactivity Timeout (sec)</label>
              <input
                type="number"
                className="form-control form-control-sm"
                disabled={!canEdit}
                value={cfg.session_inactivity_seconds}
                onChange={(e) => setCfg({ ...cfg, session_inactivity_seconds: Number(e.target.value) || 3600 })}
              />
            </div>
            <div className="col-6 col-md-4">
              <label className="form-label mb-1">Debounce Interval (ms)</label>
              <input
                type="number"
                className="form-control form-control-sm"
                disabled={!canEdit}
                value={cfg.duplicate_debounce_ms}
                onChange={(e) => setCfg({ ...cfg, duplicate_debounce_ms: Number(e.target.value) || 1500 })}
              />
            </div>
            <div className="col-6 col-md-4">
              <label className="form-label mb-1">Batch Selection Policy</label>
              <select
                className="form-select form-select-sm"
                disabled={!canEdit}
                value={cfg.batch_selection_policy}
                onChange={(e) => setCfg({ ...cfg, batch_selection_policy: e.target.value as ScannerConfig["batch_selection_policy"] })}
              >
                <option value="fefo">Automatic FEFO</option>
                <option value="exact_then_fefo">GS1 Exact Batch then FEFO</option>
                <option value="prompt">Prompt When Multiple Batches</option>
              </select>
            </div>
          </div>

          <div className="mb-3">
            <label className="form-label mb-1">Custom Pairing Server URL Override (optional)</label>
            <input
              type="url"
              className="form-control form-control-sm"
              disabled={!canEdit}
              placeholder="e.g. https://192.168.1.25:8443 or https://my-tunnel.trycloudflare.com"
              value={cfg.custom_server_url}
              onChange={(e) => setCfg({ ...cfg, custom_server_url: e.target.value })}
            />
          </div>

          <div className="mb-3">
            <div className="fw-semibold mb-1">Allowed Scanning Modules</div>
            <div className="d-flex flex-wrap gap-2">
              {availModules.map((m) => (
                <label key={m} className="badge bg-light text-dark border d-flex align-items-center gap-1 fw-normal px-2 py-1">
                  <input
                    type="checkbox"
                    disabled={!canEdit}
                    checked={cfg.allowed_modules.includes(m)}
                    onChange={() => setCfg({ ...cfg, allowed_modules: toggleArrayItem(cfg.allowed_modules, m) })}
                  />
                  {m.replace(/_/g, " ")}
                </label>
              ))}
            </div>
          </div>

          <div className="mb-3">
            <div className="fw-semibold mb-1">Allowed Barcode Formats</div>
            <div className="d-flex flex-wrap gap-2">
              {availFormats.map((f) => (
                <label key={f} className="badge bg-light text-dark border d-flex align-items-center gap-1 fw-normal px-2 py-1">
                  <input
                    type="checkbox"
                    disabled={!canEdit}
                    checked={cfg.allowed_formats.includes(f)}
                    onChange={() => setCfg({ ...cfg, allowed_formats: toggleArrayItem(cfg.allowed_formats, f) })}
                  />
                  {f}
                </label>
              ))}
            </div>
          </div>

          {canEdit && (
            <button type="button" className="btn btn-brand btn-sm" disabled={saving} onClick={() => void handleSave()}>
              {saving ? "Saving…" : "Save Scanner Settings"}
            </button>
          )}
        </div>
      )}

      {subTab === "devices" && (
        <div className="table-responsive">
          <table className="table table-sm align-middle small">
            <thead>
              <tr>
                <th>Device</th>
                <th>Mode</th>
                <th>Counter / Branch</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {devices.length === 0 && (
                <tr>
                  <td colSpan={5} className="text-muted text-center py-3">No scanner devices paired yet.</td>
                </tr>
              )}
              {devices.map((d) => (
                <tr key={d.id}>
                  <td>
                    <div className="fw-semibold">{d.device_name}</div>
                    <div className="text-muted" style={{ fontSize: "0.72rem" }}>{d.device_type}</div>
                  </td>
                  <td>{d.connection_mode}</td>
                  <td>{[d.counter, d.branch].filter(Boolean).join(" · ") || "—"}</td>
                  <td>
                    {d.is_revoked ? (
                      <span className="badge bg-secondary">Revoked</span>
                    ) : (
                      <span className="badge bg-success">Active</span>
                    )}
                  </td>
                  <td className="text-end">
                    {!d.is_revoked && (
                      <button type="button" className="btn btn-outline-danger btn-sm" onClick={() => void revokeDevice(d.id)}>
                        Revoke
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {subTab === "audit" && (
        <div className="table-responsive" style={{ maxHeight: 300 }}>
          <table className="table table-sm small">
            <thead>
              <tr>
                <th>Time</th>
                <th>Action</th>
                <th>Detail</th>
              </tr>
            </thead>
            <tbody>
              {audit.length === 0 && (
                <tr>
                  <td colSpan={3} className="text-muted text-center py-3">No scanner audit logs yet.</td>
                </tr>
              )}
              {audit.map((a) => (
                <tr key={a.id}>
                  <td className="text-nowrap">{a.created_at ? new Date(a.created_at).toLocaleString() : "—"}</td>
                  <td><code>{a.action}</code></td>
                  <td>{a.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
