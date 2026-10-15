import { createContext, useCallback, useContext, useMemo, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../lib/api";
import { SALES_BASE, type SalesUser } from "./salesTypes";

// Auth of the Sales Executive portal (Step 9b) — same shape as superadmin/SuperAdminAuth.tsx, for `/api/sales-exec/*`
// (cookie `sales_session`, tracker D1 / D10 / D27): GET /me says who is logged in; 403 "Access Denied" = not logged in.
// Mounted only inside the /sales routes.
type SalesStatus = "loading" | "authenticated" | "anonymous" | "error";

interface SalesAuthValue {
  status: SalesStatus;
  user: SalesUser | null;
  error: string | null;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  retry: () => void;
}

const ME_KEY = ["sales", "me"] as const;
const SalesAuthContext = createContext<SalesAuthValue | null>(null);

interface MeResponse {
  user: SalesUser;
}

async function fetchMe(): Promise<SalesUser | null> {
  try {
    return (await api.get<MeResponse>(`${SALES_BASE}/me`)).user;
  } catch (err) {
    if (err instanceof ApiError && err.status === 403) return null;
    throw err;
  }
}

export function SalesAuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const me = useQuery<SalesUser | null, Error>({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: Infinity });

  // Data fetched as one executive must never be shown to the next login on the same tab.
  const dropData = useCallback(() => {
    queryClient.removeQueries({ queryKey: ["sales"], predicate: (q) => q.queryKey[1] !== "me" });
  }, [queryClient]);

  const login = useCallback(
    async (username: string, password: string) => {
      await api.post(`${SALES_BASE}/login`, { username, password }); // 403 "Access Denied" on any bad credential (D27)
      const res = await api.get<MeResponse>(`${SALES_BASE}/me`);
      dropData();
      queryClient.setQueryData(ME_KEY, res.user);
    },
    [queryClient, dropData],
  );

  const logout = useCallback(async () => {
    try {
      await api.get(`${SALES_BASE}/logout`); // GET, like Flask (D27)
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 403)) throw err; // 403 = session already gone: same end state
    }
    queryClient.setQueryData(ME_KEY, null);
    dropData();
  }, [queryClient, dropData]);

  const retry = useCallback(() => {
    void me.refetch();
  }, [me]);

  const value = useMemo<SalesAuthValue>(() => {
    const user = me.data ?? null;
    const status: SalesStatus = me.isPending ? "loading" : me.isError ? "error" : user ? "authenticated" : "anonymous";
    return { status, user, error: me.isError ? me.error.message : null, login, logout, retry };
  }, [me.data, me.isPending, me.isError, me.error, login, logout, retry]);

  return <SalesAuthContext.Provider value={value}>{children}</SalesAuthContext.Provider>;
}

export function useSales(): SalesAuthValue {
  const ctx = useContext(SalesAuthContext);
  if (!ctx) throw new Error("useSales must be used inside <SalesAuthProvider>");
  return ctx;
}
