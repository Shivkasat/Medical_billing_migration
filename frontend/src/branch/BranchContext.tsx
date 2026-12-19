import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import { getActiveBranchId, setActiveBranchId, type ActiveBranch } from "../lib/branch";

export interface BranchInfo {
  id: number;
  name: string;
  code: string;
  address: string | null;
  phone: string | null;
  status: "active" | "inactive" | string;
  is_default: boolean;
  user_count?: number;
}
export interface BranchList {
  success: true;
  branches: BranchInfo[];
  default_branch_id: number | null;
  limit?: { used: number; max: number }; // owner only
}

interface BranchValue {
  /** false until GET /api/branches answered, so no page fires a request with a stale X-Branch-Id. */
  ready: boolean;
  branches: BranchInfo[]; // the branches this user can work in (active ones)
  active: BranchInfo | null; // null while "All branches" is selected
  isAll: boolean; // owner only: every branch together (reads only)
  isOwner: boolean;
  setActive: (id: ActiveBranch) => void;
}

const BranchContext = createContext<BranchValue | null>(null);

export function BranchProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [, bump] = useState(0);
  const q = useQuery({ queryKey: ["branches", "list"], queryFn: () => api.get<BranchList>("/api/branches"), staleTime: 60_000 });

  const usable = useMemo(() => (q.data?.branches ?? []).filter((b) => b.status === "active"), [q.data]);
  const isOwner = !!q.data?.limit; // the server sends `limit` to the owner only
  const stored = getActiveBranchId();
  const isAll = q.isSuccess && isOwner && usable.length > 1 && stored === "all";
  const active = isAll ? null : usable.find((b) => b.id === stored) ?? usable.find((b) => b.id === q.data?.default_branch_id) ?? usable[0] ?? null;
  const want: ActiveBranch | null = isAll ? "all" : active?.id ?? null;
  const selectionReady = q.isSuccess && want === stored;
  useEffect(() => {
    if (q.isSuccess && want !== stored) { setActiveBranchId(want); bump((n) => n + 1); }
  }, [q.isSuccess, want, stored]);

  const setActive = useCallback(
    (id: ActiveBranch) => {
      setActiveBranchId(id);
      // every screen shows branch-specific data: drop what is cached for the old branch (not the branch list / login)
      qc.invalidateQueries({ predicate: (query) => query.queryKey[0] !== "branches" && query.queryKey[0] !== "auth" });
      bump((n) => n + 1);
    },
    [qc],
  );

  const value: BranchValue = { ready: selectionReady || q.isError, branches: usable, active, isAll, isOwner, setActive };
  return <BranchContext.Provider value={value}>{children}</BranchContext.Provider>;
}

export function useBranch(): BranchValue {
  const v = useContext(BranchContext);
  if (!v) throw new Error("useBranch outside BranchProvider");
  return v;
}
