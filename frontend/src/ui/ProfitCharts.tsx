import type { ReactNode } from "react";
import { fc } from "../lib/format";

// Two small inline-SVG charts (no chart library): grouped bars Revenue / COGS / Gross Profit, and the Gross Profit trend line.
// Both read the SAME points the server built from the same filtered rows as the KPI cards.
export interface SeriesPoint {
  bucket: string;
  revenue: number;
  cogs: number;
  gross_profit: number;
}

const W = 720;
const H = 250;
const M = { l: 58, r: 12, t: 12, b: 36 };
const COLORS = { revenue: "#0d6efd", cogs: "#adb5bd", gross_profit: "#198754" };
const compact = new Intl.NumberFormat("en-IN", { notation: "compact", maximumFractionDigits: 1 });

function label(bucket: string, gran: string): string {
  if (gran === "hour") return `${bucket.slice(11, 13)}:00`;
  const d = new Date(+bucket.slice(0, 4), +bucket.slice(5, 7) - 1, bucket.length >= 10 ? +bucket.slice(8, 10) : 1);
  if (gran === "month") return d.toLocaleDateString("en-GB", { month: "short", year: "2-digit" });
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

function scale(values: number[]) {
  const lo = Math.min(0, ...values);
  const hi = Math.max(0, ...values);
  const span = hi - lo || 1;
  const y = (v: number) => M.t + (1 - (v - lo) / span) * (H - M.t - M.b);
  const ticks = [0, 1, 2, 3, 4].map((i) => lo + (span * i) / 4);
  return { y, ticks, zero: y(0) };
}

function Frame({ children, ticks, y, labels, n }: { children: ReactNode; ticks: number[]; y: (v: number) => number; labels: string[]; n: number }) {
  const step = Math.max(1, Math.ceil(n / 12));
  const slot = (W - M.l - M.r) / n;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-100" style={{ maxHeight: 280 }} role="img">
      {ticks.map((t, i) => (
        <g key={i}>
          <line x1={M.l} x2={W - M.r} y1={y(t)} y2={y(t)} stroke="#e9ecef" />
          <text x={M.l - 6} y={y(t) + 4} textAnchor="end" fontSize="11" fill="#6c757d">
            {compact.format(t)}
          </text>
        </g>
      ))}
      {children}
      {labels.map((l, i) =>
        i % step === 0 ? (
          <text key={i} x={M.l + slot * i + slot / 2} y={H - 14} textAnchor="middle" fontSize="11" fill="#6c757d">
            {l}
          </text>
        ) : null,
      )}
    </svg>
  );
}

export function RevenueCogsChart({ points, gran }: { points: SeriesPoint[]; gran: string }) {
  const n = points.length;
  const { y, ticks, zero } = scale(points.flatMap((p) => [p.revenue, p.cogs, p.gross_profit]));
  const slot = (W - M.l - M.r) / Math.max(n, 1);
  const bw = Math.min(18, slot / 3.6);
  const keys = ["revenue", "cogs", "gross_profit"] as const;
  return (
    <Frame ticks={ticks} y={y} labels={points.map((p) => label(p.bucket, gran))} n={Math.max(n, 1)}>
      <line x1={M.l} x2={W - M.r} y1={zero} y2={zero} stroke="#adb5bd" />
      {points.map((p, i) =>
        keys.map((k, j) => {
          const v = p[k];
          const x = M.l + slot * i + slot / 2 + (j - 1) * (bw + 1) - bw / 2;
          return (
            <rect key={`${i}-${k}`} x={x} width={bw} y={Math.min(y(v), zero)} height={Math.max(Math.abs(y(v) - zero), v ? 1 : 0)} fill={COLORS[k]}>
              <title>{`${label(p.bucket, gran)} \u2013 ${k === "revenue" ? "Revenue" : k === "cogs" ? "COGS" : "Gross Profit"}: ${fc(v)}`}</title>
            </rect>
          );
        }),
      )}
    </Frame>
  );
}

export function ProfitTrendChart({ points, gran }: { points: SeriesPoint[]; gran: string }) {
  const n = points.length;
  const { y, ticks, zero } = scale(points.map((p) => p.gross_profit));
  const slot = (W - M.l - M.r) / Math.max(n, 1);
  const px = (i: number) => M.l + slot * i + slot / 2;
  const path = points.map((p, i) => `${i ? "L" : "M"}${px(i).toFixed(1)},${y(p.gross_profit).toFixed(1)}`).join(" ");
  return (
    <Frame ticks={ticks} y={y} labels={points.map((p) => label(p.bucket, gran))} n={Math.max(n, 1)}>
      <line x1={M.l} x2={W - M.r} y1={zero} y2={zero} stroke="#adb5bd" />
      {n > 1 && <path d={path} fill="none" stroke={COLORS.gross_profit} strokeWidth="2" />}
      {points.map((p, i) => (
        <circle key={i} cx={px(i)} cy={y(p.gross_profit)} r={n > 40 ? 1.5 : 3} fill={p.gross_profit < 0 ? "#dc3545" : COLORS.gross_profit}>
          <title>{`${label(p.bucket, gran)} \u2013 Gross Profit: ${fc(p.gross_profit)}`}</title>
        </circle>
      ))}
    </Frame>
  );
}

export function Legend() {
  return (
    <div className="small text-muted d-flex gap-3 flex-wrap">
      {([["revenue", "Revenue"], ["cogs", "COGS"], ["gross_profit", "Gross Profit"]] as const).map(([k, l]) => (
        <span key={k}>
          <span style={{ display: "inline-block", width: 10, height: 10, background: COLORS[k], borderRadius: 2, marginRight: 4 }} />
          {l}
        </span>
      ))}
    </div>
  );
}
