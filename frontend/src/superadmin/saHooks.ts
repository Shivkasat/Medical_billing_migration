import { useCallback, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage } from "../lib/api";
import { useToast } from "../ui/Toast";

/**
 * One Super Admin action (suspend, reset password, deactivate ...). Legacy: POST form -> flash(message) -> redirect.
 * Here: run the request, toast the server's `message` (success) or the error text, then refetch every Super Admin
 * list / detail (all query keys start with "sa"; "me" is left alone). `onOk` gets the answer (e.g. to navigate away).
 */
export function useSaAction() {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);

  const run = useCallback(
    async <T extends { message?: string }>(fn: () => Promise<T>, onOk?: (res: T) => void, refetch = true): Promise<boolean> => {
      setBusy(true);
      try {
        const res = await fn();
        if (res.message) toast(res.message, "success");
        // refetch = false (delete): the page being shown no longer exists, so only mark the data stale — no 404 refetch.
        await queryClient.invalidateQueries({
          predicate: (q) => q.queryKey[0] === "sa" && q.queryKey[1] !== "me",
          refetchType: refetch ? "active" : "none",
        });
        onOk?.(res);
        return true;
      } catch (err) {
        toast(errorMessage(err), "error");
        return false;
      } finally {
        setBusy(false);
      }
    },
    [toast, queryClient],
  );

  return { busy, run };
}

/** Browser `confirm()` exactly like the legacy onsubmit="return confirm('...')" handlers. */
export const confirmAction = (text: string): boolean => window.confirm(text);
