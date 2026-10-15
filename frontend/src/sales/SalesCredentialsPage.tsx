import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { SALES_ROOT, type SalesCredentials } from "./salesTypes";

// Port of sales/send_credentials.html: "Message for <owner> (<shop>)", read-only textarea, Copy to Clipboard, Open in
// WhatsApp, and the "generated locally" note. The legacy page was the response of the POST; here the POST answer arrives
// through router state (SalesClientDetailPage). Opening / refreshing this URL directly has no answer -> a link back to the
// client (preparing the message again is a deliberate POST, it writes an audit row each time — D27).
interface State {
  credentials?: SalesCredentials;
}

export default function SalesCredentialsPage() {
  const { id } = useParams();
  const cred = (useLocation().state as State | null)?.credentials;
  const [copied, setCopied] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    document.title = cred ? `Send Credentials · ${cred.client.shop_name}` : "Send Credentials";
  }, [cred]);

  const back = (
    <Link to={`${SALES_ROOT}/clients/${id}`} className="d-inline-block mt-3">
      &laquo; Back
    </Link>
  );

  if (!cred || String(cred.client.id) !== id) {
    return (
      <>
        <div className="alert alert-info">Open the client and press “Prepare Message” to generate the login message.</div>
        {back}
      </>
    );
  }

  async function copy() {
    const text = cred?.credential_message ?? "";
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      box.current?.select(); // clipboard blocked (insecure origin / permissions): leave it selected for Ctrl+C
      return;
    }
    setCopied(true);
  }

  return (
    <>
      <h4>
        Message for {cred.owner.name} ({cred.client.shop_name})
      </h4>
      <div className="card p-4" style={{ maxWidth: 600 }}>
        <textarea ref={box} className="form-control mb-3" rows={6} readOnly value={cred.credential_message} />
        <div className="d-flex gap-2">
          <button type="button" className="btn btn-outline-secondary" onClick={() => void copy()}>
            {copied ? "Copied!" : "Copy to Clipboard"}
          </button>
          <a className="btn btn-success" target="_blank" rel="noreferrer" href={cred.whatsapp_url}>
            Open in WhatsApp
          </a>
        </div>
        <p className="text-muted small mt-3">
          Generated locally — no SMS/WhatsApp API is connected yet. Copy it or use the WhatsApp button to send manually via
          your own number.
        </p>
      </div>
      {back}
    </>
  );
}
