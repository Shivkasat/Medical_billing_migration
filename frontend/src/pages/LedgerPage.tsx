import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { useSort } from "../lib/useSort";
import SortTh from "../ui/SortTh";
import { api } from "../lib/api";
import { fc, fmtDT, r2 } from "../lib/format";
import { useDebounced, useToastOnError } from "../lib/hooks";
import { useMergedCustomers } from "../lib/queries";
import type { Customer, LedgerEntry } from "../lib/sales";
import InvoiceModal from "../ui/InvoiceModal";
import Modal from "../ui/Modal";
import PaymentModal from "../ui/PaymentModal";
import StockistLedgerPane from "./StockistLedgerPane";

// Port of the legacy Ledger tab (templates/client/index.html: markup L356-L373, #ledgerDetailModal L730-L738,
// JS loadCustomers L1788-L1816, openLedger L1818-L1839). Search filters the loaded list in the browser (legacy did too).
// Difference: the filter is case-insensitive for the typed text (legacy lower-cased the stored name but not the typed text,
// so typing capitals never matched).
// Ledger tab = two panes: Customer (first) and Stockist (second, pages/StockistLedgerPane.tsx).
export default function LedgerPage() {
  const { can } = useAuth();
  const showCustomers = can("customer.view");
  const showStockists = can("supplier.view");
  const [tab, setTab] = useState<"customer" | "stockist">(showCustomers ? "customer" : "stockist");
  return (
    <>
      <ul className="nav nav-pills mb-3">
        {showCustomers && (
          <li className="nav-item">
            <button type="button" className={`nav-link${tab === "customer" ? " active" : ""}`} onClick={() => setTab("customer")}>
              Customer
            </button>
          </li>
        )}
        {showStockists && (
          <li className="nav-item">
            <button type="button" className={`nav-link${tab === "stockist" ? " active" : ""}`} onClick={() => setTab("stockist")}>
              Stockist
            </button>
          </li>
        )}
      </ul>
      {tab === "customer" && showCustomers && <CustomerLedgerPane />}
      {tab === "stockist" && showStockists && <StockistLedgerPane />}
    </>
  );
}

function CustomerLedgerPane() {
  const navigate = useNavigate();
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim().toLowerCase());
  const customers = useMergedCustomers();   // D34: saved (Config) + bill-made customers in one list; old GET /api/customers is unchanged on the server
  useToastOnError(customers);
  const [open, setOpen] = useState<Customer | null>(null);
  const [invoiceId, setInvoiceId] = useState<number | null>(null);
  const [pay, setPay] = useState<{ id: number; invoice_no: string; balance: number } | null>(null);

  const all = customers.data?.customers ?? [];
  const found = q ? all.filter((c) => (c.customer_name || "").toLowerCase().includes(q) || (c.customer_phone || "").includes(q)) : all;
  const { sort, toggle, apply } = useSort<"bills" | "billed" | "due">();
  const rows = apply(found, (c, k) => (k === "bills" ? c.total_bills : k === "billed" ? c.total_amount : c.total_due) || 0);

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-center">
          <div className="col-12 col-md-6">
            <h6 className="fw-bold mb-0">Customer Ledger</h6>
          </div>
          <div className="col-12 col-md-6">
            <input className="form-control" placeholder="Search customer name / phone…" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
        </div>
      </div>
      <div className="card-s p-3">
        <div className="table-responsive">
          <table className="table table-hover align-middle mb-0">
            <thead>
              <tr>
                <th>Customer</th>
                <th>Phone</th>
                <SortTh label="Bills" active={sort?.key === "bills"} dir={sort?.dir} onClick={() => toggle("bills")} />
                <SortTh label="Total Billed" active={sort?.key === "billed"} dir={sort?.dir} onClick={() => toggle("billed")} />
                <SortTh label="Total Due" active={sort?.key === "due"} dir={sort?.dir} onClick={() => toggle("due")} />
                <th className="text-center">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => {
                const due = r2(c.total_due || 0);
                return (
                  <tr key={`${c.id ?? "b"}|${c.customer_phone ?? ""}|${c.customer_name}`}>
                    <td className="fw-semibold">
                      {c.customer_name}
                      {c.source === "saved" && <span className="badge bg-secondary ms-2">Saved</span>}
                    </td>
                    <td>{c.customer_phone || "-"}</td>
                    <td>{c.total_bills}</td>
                    <td>{fc(c.total_amount)}</td>
                    <td className={due > 0 ? "balance-due" : "balance-clear"}>{due > 0 ? fc(due) : "—"}</td>
                    <td className="text-center">
                      <button type="button" className="btn btn-sm btn-outline-primary" onClick={() => setOpen(c)}>
                        Ledger
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {customers.isSuccess && rows.length === 0 && <div className="text-muted text-center py-4">No customers found.</div>}
      </div>
      {open && <LedgerModal customer={open} onClose={() => setOpen(null)} onInvoice={setInvoiceId} onPay={setPay} />}
      {invoiceId !== null && (
        <InvoiceModal
          saleId={invoiceId}
          onClose={() => setInvoiceId(null)}
          onOpen={setInvoiceId}
          onRepeat={(id) => navigate("/billing", { state: { repeatSaleId: id } })}
        />
      )}
      {pay && <PaymentModal sale={pay} onClose={() => setPay(null)} />}
    </>
  );
}

function LedgerModal({
  customer,
  onClose,
  onInvoice,
  onPay,
}: {
  customer: Customer;
  onClose: () => void;
  onInvoice: (id: number) => void;
  onPay: (s: { id: number; invoice_no: string; balance: number }) => void;
}) {
  const phone = customer.customer_phone ?? "";
  const q = useQuery({
    queryKey: ["customers", "ledger", phone],
    queryFn: () => api.get<{ ledger: LedgerEntry[]; total_due: number }>(`/api/customers/${encodeURIComponent(phone)}/ledger`),
  });
  useToastOnError(q);
  const d = q.data;
  return (
    <Modal
      size="lg"
      title={
        <>
          {customer.customer_name} ·{" "}
          {d && <span className={d.total_due > 0 ? "balance-due" : "balance-clear"}>{d.total_due > 0 ? `Due: ${fc(d.total_due)}` : "No dues"}</span>}
        </>
      }
      onClose={onClose}
      footer={
        <button type="button" className="btn btn-secondary" onClick={onClose}>
          Close
        </button>
      }
    >
      <div className="modal-body">
        {d && d.ledger.length === 0 && <div className="text-muted text-center py-3">No transactions.</div>}
        {d?.ledger.map((s) => {
          const st = s.status || "paid";
          return (
            <div key={s.id} className="border rounded p-2 mb-2">
              <div className="d-flex justify-content-between align-items-start">
                <div>
                  <strong>{s.invoice_no}</strong> <span className={`badge badge-${st} ms-1`}>{st}</span>
                  <br />
                  <small className="text-muted">
                    {fmtDT(s.sale_date)} · {s.payment_mode}
                  </small>
                </div>
                <div className="text-end">
                  <div className="fw-bold">{fc(s.grand_total)}</div>
                  {s.balance > 0 ? <div className="balance-due small">Due: {fc(s.balance)}</div> : <div className="balance-clear small">Settled ✓</div>}
                </div>
              </div>
              {s.payments.length > 0 && (
                <div className="mt-1 pt-1 border-top">
                  {s.payments.map((p) => (
                    <div key={p.id} className="d-flex justify-content-between small text-muted">
                      <span>
                        {p.mode} · {p.paid_at}
                      </span>
                      <span>{fc(p.amount)}</span>
                    </div>
                  ))}
                </div>
              )}
              {s.balance > 0 && (
                <button type="button" className="btn btn-sm btn-outline-success mt-1 w-100" onClick={() => onPay({ id: s.id, invoice_no: s.invoice_no, balance: s.balance })}>
                  Record Payment ({fc(s.balance)} due)
                </button>
              )}
              <button type="button" className="btn btn-sm btn-outline-primary mt-1 ms-1" onClick={() => onInvoice(s.id)}>
                View Invoice
              </button>
            </div>
          );
        })}
      </div>
    </Modal>
  );
}
