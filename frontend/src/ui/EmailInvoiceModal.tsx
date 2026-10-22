import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { fmtDT } from "../lib/format";
import { STATUS_BADGE, type LogRow } from "../lib/reminders";
import Modal from "./Modal";

// "Send this bill" panel opened from the invoice screen: WhatsApp (the existing bot endpoint, unchanged), Email, both, or neither.
// Each channel is sent by its OWN request and keeps its OWN result, so retrying a failed email never re-sends the WhatsApp message.
interface Ctx {
  default_email: string;
  default_email_valid: boolean;
  can_save_to_customer: boolean;
  mode: string;
  mode_text: string;
  history: LogRow[];
  refund: boolean;
}
interface ChannelResult {
  state: "idle" | "sending" | "ok" | "warn" | "fail";
  message: string;
}
const IDLE: ChannelResult = { state: "idle", message: "" };
const COLOR: Record<ChannelResult["state"], string> = { idle: "", sending: "text-muted", ok: "text-success", warn: "text-warning", fail: "text-danger" };

export default function EmailInvoiceModal({ saleId, hasPhone, onClose }: { saleId: number; hasPhone: boolean; onClose: () => void }) {
  const { can } = useAuth();
  const q = useQuery({ queryKey: ["email", "invoice-context", saleId], queryFn: () => api.get<Ctx>(`/api/email/invoice-context/${saleId}`) });
  const [wantEmail, setWantEmail] = useState(true);
  const [wantWa, setWantWa] = useState(false);
  const [to, setTo] = useState<string | null>(null);
  const [save, setSave] = useState(false);
  const [email, setEmail] = useState<ChannelResult>(IDLE);
  const [wa, setWa] = useState<ChannelResult>(IDLE);
  const ctx = q.data;
  const address = to ?? ctx?.default_email ?? "";
  const canWa = can("billing.whatsapp_invoice") && hasPhone;
  const busy = email.state === "sending" || wa.state === "sending";
  // The customer's email was entered at billing (or saved before): "Email" sends straight away, no extra step.
  // With no address on file the form below asks for one, as before.
  const autoSent = useRef(false);
  useEffect(() => {
    if (ctx && ctx.default_email_valid && !ctx.refund && !autoSent.current) {
      autoSent.current = true;
      void sendEmail();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ctx]);

  async function sendEmail() {
    setEmail({ state: "sending", message: "Sending…" });
    try {
      const r = await api.post<{ sent: boolean; message: string }>(`/api/email/send-invoice/${saleId}`, { to: address, save_to_customer: save });
      setEmail({ state: r.sent ? "ok" : "warn", message: r.message });
    } catch (e) {
      setEmail({ state: "fail", message: errorMessage(e) });
    }
  }
  async function sendWa() {
    setWa({ state: "sending", message: "Sending…" });
    try {
      const r = await api.post<{ sent: boolean; message: string }>(`/api/whatsapp/send-invoice/${saleId}`);
      setWa({ state: r.sent ? "ok" : "warn", message: r.message });
    } catch (e) {
      setWa({ state: "fail", message: errorMessage(e) });
    }
  }
  // "Send" only runs channels that have not already succeeded.
  async function sendSelected() {
    const jobs: Promise<void>[] = [];
    if (wantEmail && email.state !== "ok") jobs.push(sendEmail());
    if (wantWa && wa.state !== "ok") jobs.push(sendWa());
    await Promise.all(jobs);
  }

  const noEmailAvailable = !!ctx && !ctx.default_email_valid && !address.trim();
  return (
    <Modal
      title="Send bill"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            {email.state === "idle" && wa.state === "idle" ? "Neither – close" : "Close"}
          </button>
          <button type="button" className="btn btn-brand" disabled={busy || !ctx || ctx.refund || (!wantEmail && !wantWa)} onClick={() => void sendSelected()}>
            {busy ? "Sending…" : "Send"}
          </button>
        </>
      }
    >
      <div className="modal-body">
        {q.isError && <div className="alert alert-danger">Could not load email details.</div>}
        {ctx?.refund && <div className="alert alert-warning">Refund bills cannot be emailed.</div>}
        {ctx && ctx.mode !== "live" && <div className="alert alert-info py-2 small">{ctx.mode_text}</div>}

        <div className="form-check mb-1">
          <input id="chEmail" className="form-check-input" type="checkbox" checked={wantEmail} onChange={(e) => setWantEmail(e.target.checked)} />
          <label className="form-check-label fw-semibold" htmlFor="chEmail">
            Email (PDF attached)
          </label>
        </div>
        {wantEmail && (
          <div className="ms-4 mb-3">
            <input
              type="email"
              className="form-control"
              placeholder="customer@example.com"
              value={address}
              onChange={(e) => setTo(e.target.value)}
              aria-label="Recipient email"
            />
            {noEmailAvailable && <div className="form-text text-danger">This customer has no email on file. Type one to enable email.</div>}
            {ctx?.can_save_to_customer && (
              <div className="form-check mt-1">
                <input id="saveMail" className="form-check-input" type="checkbox" checked={save} onChange={(e) => setSave(e.target.checked)} />
                <label className="form-check-label small" htmlFor="saveMail">
                  Save this address to the customer
                </label>
              </div>
            )}
            {email.state !== "idle" && (
              <div className={`small mt-1 ${COLOR[email.state]}`}>
                {email.message}{" "}
                {(email.state === "warn" || email.state === "fail") && (
                  <button type="button" className="btn btn-link btn-sm p-0 align-baseline" disabled={busy} onClick={() => void sendEmail()}>
                    Retry email
                  </button>
                )}
              </div>
            )}
          </div>
        )}

        {canWa && (
          <>
            <div className="form-check mb-1">
              <input id="chWa" className="form-check-input" type="checkbox" checked={wantWa} onChange={(e) => setWantWa(e.target.checked)} />
              <label className="form-check-label fw-semibold" htmlFor="chWa">
                WhatsApp (shop's bot number)
              </label>
            </div>
            {wa.state !== "idle" && (
              <div className={`small ms-4 mb-2 ${COLOR[wa.state]}`}>
                {wa.message}{" "}
                {(wa.state === "warn" || wa.state === "fail") && (
                  <button type="button" className="btn btn-link btn-sm p-0 align-baseline" disabled={busy} onClick={() => void sendWa()}>
                    Retry WhatsApp
                  </button>
                )}
              </div>
            )}
          </>
        )}

        {ctx && ctx.history.length > 0 && (
          <div className="mt-3 border-top pt-2">
            <div className="small text-muted mb-1">Earlier emails for this bill</div>
            {ctx.history.map((h) => (
              <div key={h.id} className="small d-flex gap-2 flex-wrap">
                <span className={`badge text-bg-${STATUS_BADGE[h.status] ?? "secondary"}`}>{h.status}</span>
                <span>{h.to}</span>
                <span className="text-muted">{fmtDT(h.created_at)}</span>
                {h.error && <span className="text-danger">{h.error}</span>}
              </div>
            ))}
          </div>
        )}
      </div>
    </Modal>
  );
}
