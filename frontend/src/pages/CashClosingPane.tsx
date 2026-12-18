import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useBranch } from "../branch/BranchContext";
import { api, errorMessage } from "../lib/api";
import { fc, fmtDT, r2, todayStr } from "../lib/format";

interface Activity {
  cash: number;
  upi: number;
  card: number;
  other: number;
  cash_expenses: number;
  total_refunds: number;
  cash_refunds_recorded?: number;
}

interface Closing extends Activity {
  opening: number;
  counted: number;
  cash_refunds: number;
  expected: number;
  difference: number;
  closed_at: string;
}

interface ClosingResponse {
  activity: Activity;
  closing: Closing | null;
}

export default function CashClosingPane() {
  const [day, setDay] = useState(todayStr);
  const { active, isAll } = useBranch();
  return (
    <section className="card-s p-3">
      <div className="d-flex flex-wrap justify-content-between gap-2 align-items-center mb-3">
        <h6 className="fw-bold mb-0">Cash Closing</h6>
        <input type="date" className="form-control w-auto" aria-label="Closing date" max={todayStr()} value={day} onChange={(e) => setDay(e.target.value)} />
      </div>
      {isAll || !active ? <div className="alert alert-info mb-0">Select a branch to close its cash drawer.</div>
        : day && <ClosingForDay key={`${active.id}-${day}`} day={day} branchId={active.id} />}
    </section>
  );
}

function ClosingForDay({ day, branchId }: { day: string; branchId: number }) {
  const client = useQueryClient();
  const queryKey = ["reports", "cash-closing", branchId, day];
  const url = `/api/reports/cash-closing?day=${day}&tz_offset=${new Date().getTimezoneOffset()}`;
  const report = useQuery({ queryKey, queryFn: () => api.get<ClosingResponse>(url) });
  const save = useMutation({
    mutationFn: (values: { opening: number; counted: number; cash_refunds: number }) => api.put<ClosingResponse>(url, values),
    onSuccess: (data) => client.setQueryData(queryKey, data),
  });
  if (report.isError) return <div className="alert alert-danger" role="alert">{errorMessage(report.error)}</div>;
  if (!report.data) return <p className="text-muted">Loading cash activity…</p>;
  return <ClosingForm key={report.data.closing?.closed_at ?? "open"} data={report.data} onSave={save.mutate} saving={save.isPending} error={save.error} />;
}

function ClosingForm({ data, onSave, saving, error }: {
  data: ClosingResponse;
  onSave: (values: { opening: number; counted: number; cash_refunds: number }) => void;
  saving: boolean;
  error: unknown;
}) {
  const { activity, closing } = data;
  const [opening, setOpening] = useState(String(closing?.opening ?? 0));
  const [refunds, setRefunds] = useState(closing ? String(Math.max(closing.cash_refunds, activity.cash_refunds_recorded ?? 0)) : String(activity.cash_refunds_recorded ?? 0));
  const [counted, setCounted] = useState(closing ? String(closing.counted) : "");
  const expected = r2(Number(opening) + activity.cash - activity.cash_expenses - Number(refunds));
  const difference = r2(Number(counted) - expected);

  function submit(e: FormEvent) {
    e.preventDefault();
    onSave({ opening: Number(opening), counted: Number(counted), cash_refunds: Number(refunds) });
  }

  return (
    <form onSubmit={submit}>
      <dl className="row mb-2">
        <dt className="col-8">Cash collected</dt><dd className="col-4 text-end">{fc(activity.cash)}</dd>
        <dt className="col-8">Cash expenses</dt><dd className="col-4 text-end">{fc(activity.cash_expenses)}</dd>
        <dt className="col-8">Recorded refunds, all modes</dt><dd className="col-4 text-end">{fc(activity.total_refunds)}</dd>
        <dt className="col-8">Recorded cash payouts</dt><dd className="col-4 text-end">{fc(activity.cash_refunds_recorded ?? 0)}</dd>
        <dt className="col-8">UPI / Card / Other</dt><dd className="col-4 text-end">{fc(activity.upi)} / {fc(activity.card)} / {fc(activity.other)}</dd>
      </dl>
      <div className="row g-3 border-top pt-2">
        {([
          ["Opening cash", opening, setOpening],
          ["Refunds paid in cash", refunds, setRefunds],
          ["Actual cash counted", counted, setCounted],
        ] as const).map(([label, value, setValue]) => (
          <label key={label} className="col-12 col-md-4">
            <span className="form-label">{label}</span>
            <input className="form-control" type="number" min="0" max="100000000" step="0.01" required value={value}
              onChange={(e) => setValue(e.target.value)} />
          </label>
        ))}
      </div>
      <div className="d-flex flex-wrap gap-3 align-items-center mt-3">
        <span>Expected cash <strong>{opening && refunds ? fc(expected) : "—"}</strong></span>
        <span>Short / excess <strong>{opening && refunds && counted ? fc(difference) : "—"}</strong></span>
        <button className="btn btn-brand ms-auto" type="submit" disabled={saving}>{saving ? "Saving…" : "Save closing"}</button>
      </div>
      {closing && <div className="text-muted small mt-2">Saved {fmtDT(closing.closed_at)} · Short / excess {fc(closing.difference)}</div>}
      {error != null && <div className="alert alert-danger mt-2" role="alert">{errorMessage(error)}</div>}
    </form>
  );
}
