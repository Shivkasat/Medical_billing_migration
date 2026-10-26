import type { SortDir } from "../lib/useSort";

// A table header cell that sorts when clicked; shows ▲ / ▼ for the active column (see lib/useSort.ts).
export default function SortTh({ label, active, dir, onClick }: { label: string; active: boolean; dir?: SortDir; onClick: () => void }) {
  return (
    <th
      role="button"
      tabIndex={0}
      style={{ cursor: "pointer", userSelect: "none", whiteSpace: "nowrap" }}
      aria-sort={active ? (dir === "asc" ? "ascending" : "descending") : "none"}
      onClick={onClick}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onClick())}
    >
      {label} <span className={active ? "" : "text-muted"}>{active ? (dir === "asc" ? "▲" : "▼") : "↕"}</span>
    </th>
  );
}
