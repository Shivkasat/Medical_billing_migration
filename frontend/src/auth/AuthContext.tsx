import { createContext, useCallback, useContext, useMemo, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../lib/api";

// Shape of GET /api/auth/me (backend: routers/auth.py:me, decision D24) — the same four values the
// Flask index() page rendered into the template (permission_codes, is_owner, user name, role name).
export interface Me {
  name: string;
  role_name: string;
  is_owner: boolean;
  permission_codes: string[];
}
interface MeResponse {
  success: true;
  user: Me;
}

export type AuthStatus = "loading" | "authenticated" | "anonymous" | "error";

interface AuthValue {
  status: AuthStatus;
  user: Me | null;
  /** Set when status === "error" (backend unreachable / 5xx — NOT the normal "not logged in" 403). */
  error: string | null;
  /** Legacy can(): owners carry the single "*" wildcard (index.html L800). */
  can: (code: string) => boolean;
  /** Legacy data-perm="a b c" = any of these; an empty list means "no permission needed". */
  canAny: (codes: readonly string[]) => boolean;
  login: (username: string, password: string) => Promise<void>;
  /** Resolves to the support-mode `return_token` (D18) — null for a normal logout. */
  logout: () => Promise<string | null>;
  retry: () => void;
}

const AUTH_KEY = ["auth", "me"] as const;
const AuthContext = createContext<AuthValue | null>(null);

async function fetchMe(): Promise<Me | null> {
  try {
    const res = await api.get<MeResponse>("/api/auth/me");
    return res.user;
  } catch (err) {
    // 403 "Access Denied" is how every client route says "no valid client session" -> just logged out.
    if (err instanceof ApiError && err.status === 403) return null;
    throw err;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const me = useQuery<Me | null, Error>({
    queryKey: AUTH_KEY,
    queryFn: fetchMe,
    staleTime: Infinity, // like the legacy page: permissions are read once per page load
  });

  // Never let one shop's cached data survive into another login on the same browser tab.
  const dropTenantData = useCallback(() => {
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== AUTH_KEY[0] });
  }, [queryClient]);

  const login = useCallback(
    async (username: string, password: string) => {
      await api.post("/api/auth/login", { username, password }); // D16: 403 "Access Denied" on bad credentials
      const res = await api.get<MeResponse>("/api/auth/me");
      dropTenantData();
      queryClient.setQueryData(AUTH_KEY, res.user);
    },
    [queryClient, dropTenantData],
  );

  const logout = useCallback(async (): Promise<string | null> => {
    let returnToken: string | null = null;
    try {
      // D18: GET, like Flask. In support mode the answer carries `return_token` (Step 9a: AppLayout sends the browser back to the Super Admin portal with it).
      const res = await api.get<{ return_token?: string | null }>("/api/auth/logout");
      returnToken = res.return_token ?? null;
    } catch (err) {
      // 403 = the session was already gone: same end state, so carry on.
      if (!(err instanceof ApiError && err.status === 403)) throw err;
    }
    queryClient.setQueryData(AUTH_KEY, null);
    dropTenantData();
    return returnToken;
  }, [queryClient, dropTenantData]);

  const retry = useCallback(() => {
    void me.refetch();
  }, [me]);

  const value = useMemo<AuthValue>(() => {
    const user = me.data ?? null;
    const codes = new Set(user?.permission_codes ?? []);
    const can = (code: string) => codes.has("*") || codes.has(code);
    const status: AuthStatus = me.isPending
      ? "loading"
      : me.isError
        ? "error"
        : user
          ? "authenticated"
          : "anonymous";
    return {
      status,
      user,
      error: me.isError ? me.error.message : null,
      can,
      canAny: (list) => list.length === 0 || list.some(can),
      login,
      logout,
      retry,
    };
  }, [me.data, me.isPending, me.isError, me.error, login, logout, retry]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
