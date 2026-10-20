import { STATUS_BADGE } from "../lib/reminders";

// Small shared pieces of the Payment Reminders screens.
export function Badge({ status }: { status: string }) {
  return <span className={`badge text-bg-${STATUS_BADGE[status] ?? "secondary"}`}>{status.replace(/_/g, " ")}</span>;
}

export function Pager({ page, total, size, onPage }: { page: number; total: number; size: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / size));
  if (pages <= 1) return <div className="small text-muted mt-2">{total} total</div>;
  return (
    <div className="d-flex align-items-center gap-2 mt-2">
      <button type="button" className="btn btn-sm btn-outline-secondary" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        Prev
      </button>
      <span className="small">
        Page {page} of {pages} · {total} total
      </span>
      <button type="button" className="btn btn-sm btn-outline-secondary" disabled={page >= pages} onClick={() => onPage(page + 1)}>
        Next
      </button>
    </div>
  );
}

export function Empty({ text }: { text: string }) {
  return <div className="text-center text-muted py-4">{text}</div>;
}
