import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import Field from "../ui/Field";
import { useToast } from "../ui/Toast";

// Config section, "WhatsApp" pill (NEW screen). API: routers/whatsapp.py (GET / PUT / DELETE /api/whatsapp/settings, GET /api/whatsapp/activity).
// View = settings.view, change / disconnect = settings.edit. The access token is write-only: the server never sends it back (only the last 4 characters).
interface Connection {
  configured: boolean;
  phone_number_id: string;
  waba_id: string;
  display_phone_number: string;
  verified_name: string;
  has_token: boolean;
  token_hint: string;
  is_enabled: boolean;
  show_price: boolean;
  show_quantity: boolean;
  daily_reply_limit: number;
  last_webhook_at: string | null;
}
interface SettingsResponse {
  connection: Connection;
  platform: { webhook_path: string; ready: boolean; dry_run: boolean };
}
interface Msg {
  id: number;
  direction: "in" | "out";
  customer: string;
  body: string | null;
  outcome: string | null;
  error: string | null;
  created_at: string | null;
}

export default function WhatsAppPane() {
  const { can } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const canEdit = can("whatsapp.edit");

  const settings = useQuery({ queryKey: ["whatsapp", "settings"], queryFn: () => api.get<SettingsResponse>("/api/whatsapp/settings") });
  const activity = useQuery({
    queryKey: ["whatsapp", "activity"],
    queryFn: () => api.get<{ messages: Msg[]; last_webhook_at: string | null }>("/api/whatsapp/activity"),
    refetchInterval: 5000, // polled (not push): fresh enough to watch a test message arrive, cheap for the server
  });
  useToastOnError(settings);

  const [pnid, setPnid] = useState("");
  const [waba, setWaba] = useState("");
  const [token, setToken] = useState("");
  const [enabled, setEnabled] = useState(false);
  const [showPrice, setShowPrice] = useState(true);
  const [showQty, setShowQty] = useState(false);
  const [limit, setLimit] = useState("200");
  const [saving, setSaving] = useState(false);

  const conn = settings.data?.connection;
  const lastWebhook = activity.data ? activity.data.last_webhook_at : conn?.last_webhook_at; // live value from the polled activity query
  useEffect(() => {
    if (!conn) return;
    setPnid(conn.phone_number_id);
    setWaba(conn.waba_id);
    setEnabled(conn.is_enabled);
    setShowPrice(conn.show_price);
    setShowQty(conn.show_quantity);
    setLimit(String(conn.daily_reply_limit));
    setToken("");
  }, [conn]);

  async function onSave() {
    const body: Record<string, unknown> = {
      phone_number_id: pnid.trim(),
      waba_id: waba.trim(),
      is_enabled: enabled,
      show_price: showPrice,
      show_quantity: showQty,
      daily_reply_limit: Number(limit),
    };
    if (token.trim()) body.access_token = token.trim();
    setSaving(true);
    try {
      await api.put("/api/whatsapp/settings", body);
      toast("WhatsApp settings saved.");
      await queryClient.invalidateQueries({ queryKey: ["whatsapp"] });
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setSaving(false);
    }
  }

  async function onDisconnect() {
    if (!window.confirm("Disconnect WhatsApp? The stored access token is deleted and the bot stops replying.")) return;
    try {
      await api.delete("/api/whatsapp/settings");
      toast("WhatsApp disconnected.");
      await queryClient.invalidateQueries({ queryKey: ["whatsapp"] });
    } catch (err) {
      toast(errorMessage(err), "error");
    }
  }

  const platform = settings.data?.platform;
  return (
    <>
      <div className="card-s p-3 mb-3">
        <h6 className="fw-bold mb-1">WhatsApp stock enquiry bot</h6>
        <p className="text-muted small mb-3">
          Customers message your WhatsApp Business number with a medicine name and get this shop&apos;s stock and price back. It only answers
          availability questions; it never bills or takes orders.
        </p>
        {platform && !platform.ready && (
          <div className="alert alert-warning py-2 small">
            The platform webhook is not configured yet (WHATSAPP_VERIFY_TOKEN / WHATSAPP_APP_SECRET missing on the server), so Meta cannot deliver messages.
          </div>
        )}
        {platform?.dry_run && <div className="alert alert-info py-2 small">Dry-run mode is on: replies are written to the server log, nothing is sent to WhatsApp.</div>}
        <div className="alert alert-secondary py-2 small">
          Every reply the bot sends is a billed WhatsApp message on your Meta account (since 1 Oct 2026). The daily limit below caps that cost.
        </div>
        {conn?.configured && (
          <p className="small mb-3">
            Connected number: <strong>{conn.display_phone_number || conn.phone_number_id}</strong>
            {conn.verified_name ? ` (${conn.verified_name})` : ""} · Token ending <code>{conn.token_hint || "—"}</code> · Last message from Meta:{" "}
            {lastWebhook ? new Date(lastWebhook).toLocaleString() : "never"}
          </p>
        )}
        <div className="row g-2">
          <Field id="wa-pnid" wrap="col-12 col-md-6" label="Phone Number ID (from Meta, numeric)" value={pnid} onChange={(e) => setPnid(e.target.value)} disabled={!canEdit} />
          <Field id="wa-waba" wrap="col-12 col-md-6" label="WhatsApp Business Account ID (optional)" value={waba} onChange={(e) => setWaba(e.target.value)} disabled={!canEdit} />
          <Field
            id="wa-token"
            wrap="col-12"
            type="password"
            autoComplete="off"
            label={conn?.has_token ? "Access token (leave blank to keep the saved one)" : "Access token"}
            value={token}
            onChange={(e) => setToken(e.target.value)}
            disabled={!canEdit}
          />
          <Field id="wa-limit" wrap="col-6 col-md-3" type="number" min={1} max={5000} label="Max replies per 24 h" value={limit} onChange={(e) => setLimit(e.target.value)} disabled={!canEdit} />
          <div className="col-12 d-flex flex-wrap gap-4 pt-2">
            <div className="form-check form-switch">
              <input className="form-check-input" type="checkbox" id="wa-price" checked={showPrice} onChange={(e) => setShowPrice(e.target.checked)} disabled={!canEdit} />
              <label className="form-check-label" htmlFor="wa-price">Show price</label>
            </div>
            <div className="form-check form-switch">
              <input className="form-check-input" type="checkbox" id="wa-qty" checked={showQty} onChange={(e) => setShowQty(e.target.checked)} disabled={!canEdit} />
              <label className="form-check-label" htmlFor="wa-qty">Show exact quantity (otherwise only In / Low / Out of stock)</label>
            </div>
            <div className="form-check form-switch">
              <input className="form-check-input" type="checkbox" id="wa-on" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} disabled={!canEdit} />
              <label className="form-check-label fw-bold" htmlFor="wa-on">Bot is ON</label>
            </div>
          </div>
        </div>
        {canEdit && (
          <div className="d-flex gap-2 mt-3">
            <button type="button" className="btn btn-primary" onClick={onSave} disabled={saving}>
              {saving ? "Checking with Meta…" : "Save"}
            </button>
            {conn?.configured && (
              <button type="button" className="btn btn-outline-danger" onClick={onDisconnect}>
                Disconnect
              </button>
            )}
          </div>
        )}
      </div>

      <div className="card-s p-3">
        <h6 className="fw-bold mb-2">Recent messages</h6>
        {activity.data?.messages.length ? (
          <div className="table-responsive">
            <table className="table table-sm align-middle mb-0">
              <thead>
                <tr><th>Time</th><th>Customer</th><th></th><th>Message</th><th>Result</th></tr>
              </thead>
              <tbody>
                {activity.data.messages.map((m) => (
                  <tr key={m.id}>
                    <td className="text-nowrap small">{m.created_at ? new Date(m.created_at).toLocaleString() : ""}</td>
                    <td className="small">{m.customer}</td>
                    <td>{m.direction === "in" ? "⬅️" : "➡️"}</td>
                    <td className="small" style={{ whiteSpace: "pre-wrap", maxWidth: 420 }}>{(m.body || "").slice(0, 300)}</td>
                    <td className="small">{m.outcome}{m.error ? ` — ${m.error}` : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-muted small mb-0">No messages yet. Send a medicine name to your WhatsApp number to test.</p>
        )}
      </div>
    </>
  );
}
