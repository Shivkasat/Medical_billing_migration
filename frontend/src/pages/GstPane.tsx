import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { fc, todayStr } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import { DateRange, validSpan, type Span } from "./ReportControls";

// Reports > GST (module 2). Everything comes from GET /api/reports/gst (definitions: backend/app/core/gst_report.py); the three
// CSV buttons are plain links to /api/reports/gst/export with the same dates, so file and screen always match.
// Output = sales less credit notes (refunds), by the rate each bill was charged at. Input = GST on the purchase lines.
interface SalesRate {
  rate: number;
  bills: number;
  refunds: number;
  taxable_sales: number;
  taxable_returns: number;
  net_taxable: number;
  gst_sales: number;
  gst_returns: number;
  net_gst: number;
  cgst: number;
  sgst: number;
  net_total: number;
}
interface PurchaseRate {
  rate: number;
  lines: number;
  taxable: number;
  gst: number;
  total: number;
}
interface GstData {
  sales: { rows: SalesRate[]; totals: Omit<SalesRate, "rate"> };
  sales_hsn?: { hsn: string; rate: number; taxable: number; gst: number }[];
  purchases: { rows: PurchaseRate[]; totals: Omit<PurchaseRate, "rate"> };
}

const rateLabel = (r: number) => (r === 0 ? "0% (nil / exempt)" : `${r}%`);

export function GstPane() {
  const [span, setSpan] = useState<Span>({ from: todayStr().slice(0, 8) + "01", to: todayStr() }); // this month: the usual filing period
  const params = new URLSearchParams();
  if (span.from) params.set("date_from", span.from);
  if (span.to) params.set("date_to", span.to);
  params.set("tz_offset", String(new Date().getTimezoneOffset()));
  const qs = params.toString();

  const q = useQuery({
    queryKey: ["reports", "gst", qs],
    queryFn: () => api.get<GstData>(`/api/reports/gst?${qs}`),
    enabled: validSpan(span),
    placeholderData: keepPreviousData,
  });
  useToastOnError(q);
  const d = q.data;
  const st = d?.sales.totals;
  const pt = d?.purchases.totals;
  const ok = validSpan(span);
  const exp = (section: string, label: string) => (
    <a className={`btn btn-sm btn-outline-secondary${ok ? "" : " disabled"}`} href={`/api/reports/gst/export?section=${section}&${qs}`}>
      {label}
    </a>
  );

  return (
    <div className="card-s p-3">
      <div className="d-flex flex-wrap align-items-end gap-2 mb-3">
        <DateRange value={span} onChange={setSpan} />
        <div className="d-flex flex-wrap gap-2 ms-auto">
          {exp("rates", "Summary CSV")}
          {exp("bills", "Bills CSV")}
          {exp("purchases", "Purchase lines CSV")}
          {exp("hsn", "Sales HSN CSV")}
        </div>
      </div>

      <div className="row g-2 mb-3">
        {[
          ["Net Taxable Sales", fc(st?.net_taxable), "bg-g1"],
          ["Output GST (net)", fc(st?.net_gst), "bg-g3"],
          ["CGST / SGST", `${fc(st?.cgst)} / ${fc(st?.sgst)}`, "bg-g2"],
          ["Input GST (purchases)", fc(pt?.gst), "bg-g6"],
        ].map(([label, value, cls]) => (
          <div key={label} className="col-6 col-md-3">
            <div className={`stat-card ${cls}`}>
              <div className="lbl">{label}</div>
              <h3 style={{ fontSize: "1.15rem" }}>{value}</h3>
            </div>
          </div>
        ))}
      </div>

      <h6 className="fw-bold">Sales (output) by GST rate</h6>
      <div className="table-responsive mb-3">
        <table className="table table-sm table-hover align-middle mb-0">
          <thead>
            <tr>
              <th>GST rate</th>
              <th className="text-end">Bills</th>
              <th className="text-end">Taxable sales</th>
              <th className="text-end">Returns</th>
              <th className="text-end">Net taxable</th>
              <th className="text-end">Net GST</th>
              <th className="text-end">CGST</th>
              <th className="text-end">SGST</th>
              <th className="text-end">Net invoice value</th>
            </tr>
          </thead>
          <tbody>
            {d?.sales.rows.map((r) => (
              <tr key={r.rate}>
                <td className="fw-semibold">{rateLabel(r.rate)}</td>
                <td className="text-end">{r.bills}{r.refunds ? ` (+${r.refunds} refunds)` : ""}</td>
                <td className="text-end">{fc(r.taxable_sales)}</td>
                <td className="text-end">{r.taxable_returns ? fc(-r.taxable_returns) : "-"}</td>
                <td className="text-end">{fc(r.net_taxable)}</td>
                <td className="text-end">{fc(r.net_gst)}</td>
                <td className="text-end">{fc(r.cgst)}</td>
                <td className="text-end">{fc(r.sgst)}</td>
                <td className="text-end">{fc(r.net_total)}</td>
              </tr>
            ))}
            {d && d.sales.rows.length > 0 && st && (
              <tr className="fw-bold table-light">
                <td>Total</td>
                <td className="text-end">{st.bills}</td>
                <td className="text-end">{fc(st.taxable_sales)}</td>
                <td className="text-end">{st.taxable_returns ? fc(-st.taxable_returns) : "-"}</td>
                <td className="text-end">{fc(st.net_taxable)}</td>
                <td className="text-end">{fc(st.net_gst)}</td>
                <td className="text-end">{fc(st.cgst)}</td>
                <td className="text-end">{fc(st.sgst)}</td>
                <td className="text-end">{fc(st.net_total)}</td>
              </tr>
            )}
          </tbody>
        </table>
        {d && d.sales.rows.length === 0 && <div className="text-muted text-center py-3">No sales in this period.</div>}
      </div>

      {!!d?.sales_hsn?.length && <>
        <h6 className="fw-bold">Net sales by HSN and GST rate</h6>
        <p className="small text-muted">Includes invoices and credit notes with item-wise GST.</p>
        <div className="table-responsive mb-3">
          <table className="table table-sm table-hover align-middle mb-0">
            <thead><tr><th>HSN</th><th>GST rate</th><th className="text-end">Net taxable</th><th className="text-end">Net GST</th></tr></thead>
            <tbody>{d.sales_hsn.map((row) => (
              <tr key={`${row.hsn}-${row.rate}`}>
                <td>{row.hsn || "Unspecified"}</td><td>{rateLabel(row.rate)}</td>
                <td className="text-end">{fc(row.taxable)}</td><td className="text-end">{fc(row.gst)}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </>}
      <h6 className="fw-bold">Purchases (input) by GST rate</h6>
      <div className="table-responsive mb-2">
        <table className="table table-sm table-hover align-middle mb-0">
          <thead>
            <tr>
              <th>GST rate</th>
              <th className="text-end">Lines</th>
              <th className="text-end">Taxable value</th>
              <th className="text-end">GST</th>
              <th className="text-end">Total</th>
            </tr>
          </thead>
          <tbody>
            {d?.purchases.rows.map((r) => (
              <tr key={r.rate}>
                <td className="fw-semibold">{rateLabel(r.rate)}</td>
                <td className="text-end">{r.lines}</td>
                <td className="text-end">{fc(r.taxable)}</td>
                <td className="text-end">{fc(r.gst)}</td>
                <td className="text-end">{fc(r.total)}</td>
              </tr>
            ))}
            {d && d.purchases.rows.length > 0 && pt && (
              <tr className="fw-bold table-light">
                <td>Total</td>
                <td className="text-end">{pt.lines}</td>
                <td className="text-end">{fc(pt.taxable)}</td>
                <td className="text-end">{fc(pt.gst)}</td>
                <td className="text-end">{fc(pt.total)}</td>
              </tr>
            )}
          </tbody>
        </table>
        {d && d.purchases.rows.length === 0 && <div className="text-muted text-center py-3">No purchases in this period.</div>}
      </div>

      <small className="text-muted d-block">
        Each bill is reported at the GST rate it was charged at. Refunds are credit notes and reduce the net figures. CGST / SGST are equal halves of the net GST
        (every sale is treated as within the state; IGST is not tracked). Purchase GST comes from the rate typed on each purchase line, by bill date; purchase returns
        are not adjusted, so this is not a net-payable figure. Customer GSTIN and HSN-wise totals are not available.
      </small>
    </div>
  );
}
