import { useMemo, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { useBranch } from "../branch/BranchContext";
import { api, errorMessage } from "../lib/api";
import { dateParams, useDateFilter } from "../lib/dateFilter";
import { fc, fmtDT } from "../lib/format";
import { useDebounced } from "../lib/hooks";
import type { SaleRow } from "../lib/sales";
import DateFilterControls from "../ui/DateFilterControls";
import InvoicePrintModal from "../ui/InvoicePrintModal";

const invoiceOrder = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

export default function PrintPage() {
  const { active, isAll } = useBranch();
  const dates = useDateFilter("today");
  const [search, setSearch] = useState("");
  const term = useDebounced(search.trim());
  const params = dateParams(dates.range);
  if (term) params.set("q", term);
  const queryString = params.toString();
  const bills = useQuery({
    queryKey: ["sales", "print-list", isAll ? "all" : active?.id, queryString],
    queryFn: () => api.get<{ sales: SaleRow[] }>(`/api/sales?${queryString}`),
  });
  const rows = useMemo(() => [...(bills.data?.sales ?? [])].sort((a, b) => invoiceOrder.compare(a.invoice_no, b.invoice_no)), [bills.data]);
  const [selected, setSelected] = useState<Map<number, SaleRow>>(new Map());
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [rangeError, setRangeError] = useState("");
  const [preview, setPreview] = useState<SaleRow[] | null>(null);
  const resultsReady = bills.isSuccess && term === search.trim();
  const visibleSelected = rows.filter(({ id }) => selected.has(id)).length;
  const allSelected = rows.length > 0 && visibleSelected === rows.length;

  function select(items: SaleRow[], checked: boolean) {
    setSelected((current) => {
      const next = new Map(current);
      for (const row of items) {
        if (checked) next.set(row.id, row);
        else next.delete(row.id);
      }
      return next;
    });
  }

  function selectRange(e: FormEvent) {
    e.preventDefault();
    if (!resultsReady) return;
    const first = rows.findIndex((row) => row.invoice_no.toUpperCase() === from.trim().toUpperCase());
    const last = rows.findIndex((row) => row.invoice_no.toUpperCase() === to.trim().toUpperCase());
    if (first < 0 || last < 0) {
      setRangeError("Enter both full invoice numbers from the current results. Change the date filter if needed.");
      return;
    }
    setRangeError("");
    select(rows.slice(Math.min(first, last), Math.max(first, last) + 1), true);
  }

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-center">
          <div className="col-12 col-md"><h6 className="fw-bold mb-0">Print invoices</h6></div>
          <div className="col-12 col-md-5">
            <input className="form-control" aria-label="Search invoices" placeholder="Search invoice or customer" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
        </div>
        <div className="row g-2 mt-1"><DateFilterControls f={dates} /></div>
        <form className="row g-2 align-items-end border-top pt-2 mt-3" onSubmit={selectRange}>
          <div className="col-6 col-md-3">
            <label className="form-label" htmlFor="print-from">From invoice no.</label>
            <input id="print-from" className="form-control" value={from} onChange={(e) => { setFrom(e.target.value); setRangeError(""); }} />
          </div>
          <div className="col-6 col-md-3">
            <label className="form-label" htmlFor="print-to">To invoice no.</label>
            <input id="print-to" className="form-control" value={to} onChange={(e) => { setTo(e.target.value); setRangeError(""); }} />
          </div>
          <div className="col-auto">
            <button type="submit" className="btn btn-outline-primary" disabled={!resultsReady || !from.trim() || !to.trim()}>Select range</button>
          </div>
          {rangeError && <div className="col-12 text-danger small" role="alert">{rangeError}</div>}
        </form>
      </div>
      <div className="card-s p-3">
        <div className="d-flex gap-2 flex-wrap align-items-center mb-3">
          <span className="text-muted small me-auto" aria-live="polite">
            {selected.size} selected{resultsReady && selected.size > visibleSelected && ` (${selected.size - visibleSelected} outside current filters)`}
          </span>
          <button type="button" className="btn btn-outline-secondary" disabled={!selected.size} onClick={() => setSelected(new Map())}>Clear selection</button>
          <button type="button" className="btn btn-brand" disabled={!selected.size} onClick={() => setPreview([...selected.values()].sort((a, b) => invoiceOrder.compare(a.invoice_no, b.invoice_no)))}>
            Preview &amp; print
          </button>
        </div>
        {bills.isError && <div className="alert alert-danger" role="alert">{errorMessage(bills.error)} <button type="button" className="btn btn-sm btn-outline-danger ms-2" onClick={() => void bills.refetch()}>Retry</button></div>}
        {!bills.isError && !resultsReady && <div className="text-muted text-center py-3">Loading invoices…</div>}
        {resultsReady && (rows.length ? (
          <div className="table-responsive">
            <table className="table table-hover align-middle mb-0">
              <thead><tr>
                <th><input type="checkbox" className="form-check-input" aria-label="Select all matching invoices" checked={allSelected} ref={(input) => { if (input) input.indeterminate = visibleSelected > 0 && !allSelected; }} onChange={(e) => select(rows, e.target.checked)} /></th>
                <th>Invoice</th><th>Date</th><th>Customer</th><th className="text-end">Total</th>
              </tr></thead>
              <tbody>{rows.map((row) => (
                <tr key={row.id}>
                  <td><input type="checkbox" className="form-check-input" aria-label={`Select ${row.invoice_no}`} checked={selected.has(row.id)} onChange={(e) => select([row], e.target.checked)} /></td>
                  <td className="fw-semibold">{row.invoice_no}</td>
                  <td className="text-nowrap">{fmtDT(row.sale_date)}</td>
                  <td>{row.customer_name || "Walk-in"}</td>
                  <td className="text-end">{fc(row.grand_total ?? 0)}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <div className="text-muted text-center py-3">No invoices found for these filters.</div>)}
      </div>
      {preview && <InvoicePrintModal bills={preview} onClose={() => setPreview(null)} />}
    </>
  );
}
