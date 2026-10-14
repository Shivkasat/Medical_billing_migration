import { createContext, useCallback, useContext, useMemo, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../lib/api";
import { SA_BASE, type SaUser } from "./saTypes";

// Auth of the Super Admin portal (Step 9a) — same idea as auth/AuthContext.tsx, but for `/api/superadmin/*`
// (cookie `sa_session`, tracker D1 / D10 / D28): GET /me says who is logged in; 403 "Access Denied" = not logged in.
// It is mounted only inside the /superadmin routes, so the client portal never sees it.
type SaStatus = "loading" | "authenticated" | "anonymous" | "error";

interface SaAuthValue {
  status: SaStatus;
  user: SaUser | null;
  error: string | null;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  retry: () => void;
}

const ME_KEY = ["sa", "me"] as const;
const SaAuthContext = createContext<SaAuthValue | null>(null);

interface MeResponse {
  user: SaUser;
}

async function fetchMe(): Promise<SaUser | null> {
  try {
    return (await api.get<MeResponse>(`${SA_BASE}/me`)).user;
  } catch (err) {
    if (err instanceof ApiError && err.status === 403) return null;
    throw err;
  }
}

export function SuperAdminAuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const me = useQuery<SaUser | null, Error>({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: Infinity });

  // Nothing fetched as one admin may stay in the cache for the next login on the same tab.
  const dropData = useCallback(() => {
    queryClient.removeQueries({ queryKey: ["sa"], predicate: (q) => q.queryKey[1] !== "me" });
  }, [queryClient]);

  const login = useCallback(
    async (username: string, password: string) => {
      await api.post(`${SA_BASE}/login`, { username, password }); // 403 "Access Denied" on any bad credential (D28)
      const res = await api.get<MeResponse>(`${SA_BASE}/me`);
      dropData();
      queryClient.setQueryData(ME_KEY, res.user);
    },
    [queryClient, dropData],
  );

  const logout = useCallback(async () => {
    try {
      await api.get(`${SA_BASE}/logout`); // GET, like Flask (D28)
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 403)) throw err; // 403 = session already gone: same end state
    }
    queryClient.setQueryData(ME_KEY, null);
    dropData();
  }, [queryClient, dropData]);

  const retry = useCallback(() => {
    void me.refetch();
  }, [me]);

  const value = useMemo<SaAuthValue>(() => {
    const user = me.data ?? null;
    const status: SaStatus = me.isPending ? "loading" : me.isError ? "error" : user ? "authenticated" : "anonymous";
    return { status, user, error: me.isError ? me.error.message : null, login, logout, retry };
  }, [me.data, me.isPending, me.isError, me.error, login, logout, retry]);

  return <SaAuthContext.Provider value={value}>{children}</SaAuthContext.Provider>;
}

export function useSuperAdmin(): SaAuthValue {
  const ctx = useContext(SaAuthContext);
  if (!ctx) throw new Error("useSuperAdmin must be used inside <SuperAdminAuthProvider>");
  return ctx;
}
