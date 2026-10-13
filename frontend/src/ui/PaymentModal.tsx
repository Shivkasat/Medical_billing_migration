import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "../lib/api";
import { fc } from "../lib/format";
import Modal from "./Modal";
import { useToast } from "./Toast";

// Port of the legacy #addPaymentModal (templates/client/index.html L740-L758) + openAddPayment L1762 / save L1771-L1786.
// Used by Sales history and the Customer ledger.
export default function PaymentModal({
  sale,
  onClose,
}: {
  sale: { id: number; invoice_no: string; balance: number };
  onClose: () => void;
}) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [amount, setAmount] = useState(String(sale.balance));
  const [mode, setMode] = useState("Cash");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  async function save() {
    const amt = parseFloat(amount) || 0;
    if (amt <= 0) {
      toast("Amount must be > 0.", "error");
      return;
    }
    setBusy(true);
    try {
      const d = await api.post<{ status: string }>(`/api/sales/${sale.id}/payments`, { amount: amt, mode, note: note.trim() });
      toast(`Payment saved. Status: ${d.status}.`, "success");
      void queryClient.invalidateQueries({ queryKey: ["sales"] });
      void queryClient.invalidateQueries({ queryKey: ["customers"] });
      onClose();
    } catch (e) {
      toast(errorMessage(e), "error");
      setBusy(false);
    }
  }

  return (
    <Modal
      title="Record Payment"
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
          Invoice: <strong>{sale.invoice_no}</strong> &nbsp; Balance: <strong className="text-danger">{fc(sale.balance)}</strong>
        </p>
        <div className="mb-2">
          <label className="form-label" htmlFor="paymentAmount">
            Amount ₹ *
          </label>
          <input id="paymentAmount" type="number" className="form-control" min={0} step={0.01} value={amount} onChange={(e) => setAmount(e.target.value)} />
        </div>
        <div className="mb-2">
          <label className="form-label" htmlFor="paymentMode">
            Mode
          </label>
          <select id="paymentMode" className="form-select" value={mode} onChange={(e) => setMode(e.target.value)}>
            <option>Cash</option>
            <option>UPI</option>
            <option>Card</option>
            <option>Bank Transfer</option>
          </select>
        </div>
        <div className="mb-2">
          <label className="form-label" htmlFor="paymentNote">
            Note
          </label>
          <input id="paymentNote" className="form-control" placeholder="Optional" value={note} onChange={(e) => setNote(e.target.value)} />
        </div>
      </div>
    </Modal>
  );
}
