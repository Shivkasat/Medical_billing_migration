import { useState } from "react";

// Click a column header: 1st click = high -> low (desc), 2nd = low -> high (asc), 3rd = back to the list's own order.
export type SortDir = "asc" | "desc";

export function useSort<K extends string>() {
  const [sort, setSort] = useState<{ key: K; dir: SortDir } | null>(null);
  const toggle = (key: K) =>
    setSort((s) => (!s || s.key !== key ? { key, dir: "desc" } : s.dir === "desc" ? { key, dir: "asc" } : null));
  /** Sorted copy (stable; the original order is kept for ties and when no sort is active). */
  const apply = <T,>(rows: T[], value: (row: T, key: K) => number): T[] => {
    if (!sort) return rows;
    const m = sort.dir === "asc" ? 1 : -1;
    return rows.map((r, i) => ({ r, i })).sort((a, b) => m * (value(a.r, sort.key) - value(b.r, sort.key)) || a.i - b.i).map((x) => x.r);
  };
  return { sort, toggle, apply };
}
