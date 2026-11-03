import { Fragment, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { fc, todayStr } from "../lib/format";
import { useDebounced, useToastOnError } from "../lib/hooks";
import { Pager, usePaging, useResetPage, type PageInfo } from "./ReportControls";

// Reports > Ageing (module 4): who owes how much, by how old the bills are. From GET /api/reports/ageing
// (definitions: backend/app/core/outstanding_ageing.py - the same "owed" rule as the Dashboard Total Due and the Ledger).
// The bucket cards are filters: tap one to see only the customers who owe in that age band. CSV links use the same filters.
type Bucket = "" | "b0" | "b31" | "b61" | "b90";
interface Bill {
  sale_id: number;
  invoice_no: string;
  bill_date: string | null;
  total: number;
  paid: number;
  balance: number;
  age_days: number;
  bucket: string;
}
interface Cust {
  name: string;
  phone: string;
  bill_count: number;
  total: number;
  b0: number;
  b31: number;
  b61: number;
  b90: number;
  oldest_date: string | null;
  oldest_days: number;
  bills: Bill[];
}
interface Data extends PageInfo {
  as_of: string;
  summary: { customers: number; bills: number; total: number; buckets: { key: Bucket; label: string; amount: number; customers: number; bills: number }[] };
  customers: Cust[];
}

const dShort = (iso: string | null) => (iso ? new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "-");
const CLS: Record<string, string> = { b0: "bg-g2", b31: "bg-g3", b61: "bg-g6", b90: "bg-g5" };

export function AgeingPane() {
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<"total" | "oldest" | "name">("total");
  const [bucket, setBucket] = useState<Bucket>("");
  const [open, setOpen] = useState<string | null>(null);
  const { page, setPage, pageSize, setPageSize } = usePaging();
  const text = useDebounced(search.trim());
  useResetPage(setPage, [text, sort, bucket, pageSize]);

  const params = new URLSearchParams({ sort, local_date: todayStr(), tz_offset: String(new Date().getTimezoneOffset()) });
  if (text) params.set("q", text);
  if (bucket) params.set("bucket", bucket);
  const exportQs = params.toString();
  params.set("page", String(page));
  params.set("page_size", String(pageSize));
  const q = useQuery({
    queryKey: ["reports", "ageing", params.toString()],
    queryFn: () => api.get<Data>(`/api/reports/ageing?${params.toString()}`),
    placeholderData: keepPreviousData,
  });
  useToastOnError(q);
  const d = q.data;
  const rows = d?.customers ?? [];
  const key = (c: Cust) => `${c.phone}|${c.name}`;

  return (
    <div className="card-s p-3">
      <div className="d-flex flex-wrap align-items-center gap-2 mb-3">
        <h6 className="fw-bold mb-0 me-auto">Outstanding ageing (udhaar)</h6>
        <input type="search" className="form-control form-control-sm" style={{ maxWidth: 220 }} placeholder="Customer name or phone" aria-label="Search customers" value={search} onChange={(e) => setSearch(e.target.value)} />
        <select className="form-select form-select-sm" style={{ width: "auto" }} aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}>
          <option value="total">Biggest due first</option>
          <option value="oldest">Oldest bill first</option>
          <option value="name">Name A-Z</option>
        </select>
        <a className="btn btn-sm btn-outline-secondary" href={`/api/reports/ageing/export?section=customers&${exportQs}`}>
          Customers CSV
        </a>
        <a className="btn btn-sm btn-outline-secondary" href={`/api/reports/ageing/export?section=bills&${exportQs}`}>
          Bills CSV
        </a>
      </div>

      <div className="row g-2 mb-3">
        <div className="col-12 col-md">
          <div className={`stat-card bg-g1${bucket === "" ? " border border-3 border-dark" : ""}`} role="button" tabIndex={0} onClick={() => setBucket("")} onKeyDown={(e) => e.key === "Enter" && setBucket("")}>
            <div className="lbl">Total due</div>
            <h3 style={{ fontSize: "1.15rem" }}>{fc(d?.summary.total)}</h3>
            <div className="small opacity-75">{d?.summary.customers ?? 0} customers, {d?.summary.bills ?? 0} bills</div>
          </div>
        </div>
        {d?.summary.buckets.map((b) => (
          <div key={b.key} className="col-6 col-md">
            <div className={`stat-card ${CLS[b.key]}${bucket === b.key ? " border border-3 border-dark" : ""}`} role="button" tabIndex={0} onClick={() => setBucket(bucket === b.key ? "" : b.key)} onKeyDown={(e) => e.key === "Enter" && setBucket(bucket === b.key ? "" : b.key)}>
              <div className="lbl">{b.label}</div>
              <h3 style={{ fontSize: "1.15rem" }}>{fc(b.amount)}</h3>
              <div className="small opacity-75">{b.customers} customers, {b.bills} bills</div>
            </div>
          </div>
        ))}
      </div>

      <div className="table-responsive">
        <table className="table table-hover align-middle mb-0">
          <thead>
            <tr>
              <th>Customer</th>
              <th className="text-end">Bills</th>
              <th className="text-end">0-30</th>
              <th className="text-end">31-60</th>
              <th className="text-end">61-90</th>
              <th className="text-end">90+</th>
              <th className="text-end">Total due</th>
              <th>Oldest bill</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((c) => (
              <Fragment key={key(c)}>
                <tr role="button" style={{ cursor: "pointer" }} onClick={() => setOpen(open === key(c) ? null : key(c))}>
                  <td className="fw-semibold">
                    {c.name}
                    {c.phone && <small className="text-muted d-block">{c.phone}</small>}
                  </td>
                  <td className="text-end">{c.bill_count}</td>
                  <td className="text-end">{c.b0 ? fc(c.b0) : "-"}</td>
                  <td className="text-end">{c.b31 ? fc(c.b31) : "-"}</td>
                  <td className="text-end">{c.b61 ? fc(c.b61) : "-"}</td>
                  <td className="text-end">{c.b90 ? <span className="text-danger fw-semibold">{fc(c.b90)}</span> : "-"}</td>
                  <td className="text-end fw-bold">{fc(c.total)}</td>
                  <td>
                    {dShort(c.oldest_date)} <small className="text-muted">({c.oldest_days}d)</small>
                  </td>
                </tr>
                {open === key(c) && (
                  <tr>
                    <td colSpan={8} className="bg-light">
                      <table className="table table-sm mb-0">
                        <thead>
                          <tr>
                            <th>Invoice</th>
                            <th>Date</th>
                            <th className="text-end">Bill total</th>
                            <th className="text-end">Paid</th>
                            <th className="text-end">Balance</th>
                            <th className="text-end">Age (days)</th>
                          </tr>
                        </thead>
                        <tbody>
                          {c.bills.map((b) => (
                            <tr key={b.sale_id}>
                              <td>{b.invoice_no}</td>
                              <td>{dShort(b.bill_date)}</td>
                              <td className="text-end">{fc(b.total)}</td>
                              <td className="text-end">{fc(b.paid)}</td>
                              <td className="text-end fw-semibold">{fc(b.balance)}</td>
                              <td className="text-end">{b.age_days}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
      {q.isSuccess && rows.length === 0 && <div className="text-muted text-center py-3">{text || bucket ? "No customers match these filters." : "Nobody owes you anything. 🎉"}</div>}
      <Pager info={d} noun="customers" onPage={setPage} onPageSize={setPageSize} />
      <small className="text-muted d-block mt-2">
        {d ? `As of ${dShort(d.as_of)}. ` : ""}Age = days since the bill date. Owed = bill total less payments (the same figure as the Dashboard Total Due and the Ledger); refunds are not netted.
        Bills without a phone are grouped by name; tap a customer to see their bills.
      </small>
    </div>
  );
}
