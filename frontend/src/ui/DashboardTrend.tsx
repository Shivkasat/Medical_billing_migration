import { fc } from "../lib/format";

// 30-day sales trend for the Dashboard: one bar per local day (inline SVG, no chart library, same style as ProfitCharts).
// The server sends every day (days without a sale = 0), so the bars are evenly spaced and the axis never skips a day.
export interface TrendPoint {
  date: string; // YYYY-MM-DD, local day
  sales: number;
  bills: number;
}

const W = 720;
const H = 220;
const M = { l: 52, r: 10, t: 10, b: 30 };
const compact = new Intl.NumberFormat("en-IN", { notation: "compact", maximumFractionDigits: 1 });

const dayLabel = (iso: string): string => new Date(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10)).toLocaleDateString("en-GB", { day: "numeric", month: "short" });

export default function DashboardTrend({ points }: { points: TrendPoint[] }) {
  const n = Math.max(points.length, 1);
  const hi = Math.max(1, ...points.map((p) => p.sales));
  const lo = Math.min(0, ...points.map((p) => p.sales)); // a day with more refunds than sales goes below zero
  const span = hi - lo || 1;
  const y = (v: number) => M.t + (1 - (v - lo) / span) * (H - M.t - M.b);
  const slot = (W - M.l - M.r) / n;
  const bw = Math.max(2, slot * 0.7);
  const zero = y(0);
  const ticks = [0, 1, 2, 3, 4].map((i) => lo + (span * i) / 4);
  const step = Math.max(1, Math.ceil(n / 8));
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-100" style={{ maxHeight: 260 }} role="img" aria-label="Sales in the last 30 days">
      {ticks.map((t, i) => (
        <g key={i}>
          <line x1={M.l} x2={W - M.r} y1={y(t)} y2={y(t)} stroke="#e9ecef" />
          <text x={M.l - 6} y={y(t) + 4} textAnchor="end" fontSize="11" fill="#6c757d">
            {compact.format(t)}
          </text>
        </g>
      ))}
      <line x1={M.l} x2={W - M.r} y1={zero} y2={zero} stroke="#adb5bd" />
      {points.map((p, i) => (
        <rect key={p.date} x={M.l + slot * i + (slot - bw) / 2} width={bw} y={Math.min(y(p.sales), zero)} height={Math.max(Math.abs(y(p.sales) - zero), p.sales ? 1 : 0)} fill={p.sales < 0 ? "#dc3545" : "#198754"}>
          <title>{`${dayLabel(p.date)}: ${fc(p.sales)} (${p.bills} bill${p.bills === 1 ? "" : "s"})`}</title>
        </rect>
      ))}
      {points.map((p, i) =>
        i % step === 0 ? (
          <text key={p.date} x={M.l + slot * i + slot / 2} y={H - 10} textAnchor="middle" fontSize="11" fill="#6c757d">
            {dayLabel(p.date)}
          </text>
        ) : null,
      )}
    </svg>
  );
}
