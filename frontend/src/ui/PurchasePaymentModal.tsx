import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "../lib/api";
import { fc } from "../lib/format";
import { FULL_PAY_MODES } from "../lib/purchaseBills";
import Modal from "./Modal";
import { useToast } from "./Toast";

// Record a payment made TO a stockist against one purchase bill (twin of PaymentModal, which is for customer bills).
// POST /api/purchase-bills/{id}/payments - the server refuses an amount above the balance.
export default function PurchasePaymentModal({
  bill,
  onClose,
}: {
  bill: { id: number; invoice_no: string | null; balance: number };
  onClose: () => void;
}) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [amount, setAmount] = useState(String(bill.balance));
  const [mode, setMode] = useState<string>("Cash");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  async function save() {
    const amt = parseFloat(amount) || 0;
    if (amt <= 0) {
      toast("Amount must be > 0.", "error");
      return;
    }
    if (amt > bill.balance + 0.01) {
      toast(`Amount is more than the balance (${fc(bill.balance)}).`, "error");
      return;
    }
    setBusy(true);
    try {
      const d = await api.post<{ status: string }>(`/api/purchase-bills/${bill.id}/payments`, { amount: amt, mode, note: note.trim() });
      toast(`Payment saved. Status: ${d.status}.`, "success");
      void queryClient.invalidateQueries({ queryKey: ["purchase-bills"] });
      onClose();
    } catch (e) {
      toast(errorMessage(e), "error");
      setBusy(false);
    }
  }

  return (
    <Modal
      title="Record Payment to Stockist"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="btn btn-success" disabled={busy} onClick={() => void save()}>
            Save Payment
          </button>
        </>
      }
    >
      <div className="modal-body">
        <p className="mb-2">
          Bill: <strong>{bill.invoice_no || `#${bill.id}`}</strong> &nbsp; Balance: <strong className="text-danger">{fc(bill.balance)}</strong>
        </p>
        <div className="mb-2">
          <label className="form-label" htmlFor="ppAmount">
            Amount ₹ *
          </label>
          <input id="ppAmount" type="number" className="form-control" min={0} step={0.01} value={amount} onChange={(e) => setAmount(e.target.value)} />
        </div>
        <div className="mb-2">
          <label className="form-label" htmlFor="ppMode">
            Mode
          </label>
          <select id="ppMode" className="form-select" value={mode} onChange={(e) => setMode(e.target.value)}>
            {FULL_PAY_MODES.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
        </div>
        <div className="mb-2">
          <label className="form-label" htmlFor="ppNote">
            Note
          </label>
          <input id="ppNote" className="form-control" placeholder="Optional" value={note} onChange={(e) => setNote(e.target.value)} />
        </div>
      </div>
    </Modal>
  );
}
