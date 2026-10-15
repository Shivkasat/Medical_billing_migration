import { useCallback, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage } from "../lib/api";
import { useToast } from "../ui/Toast";

/**
 * One Sales Executive action (renew, assign trial, ...). Legacy: POST form -> flash(message) -> redirect.
 * Here: run the request, toast the server's `message` (when it has one) or the error text, then refetch every Sales
 * list / detail (all query keys start with "sales"; "me" is left alone). `onOk` gets the answer.
 * Same idea as superadmin/saHooks.ts `useSaAction` (kept separate: other cache prefix).
 */
export function useSalesAction() {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);

  const run = useCallback(
    async <T extends { message?: string }>(fn: () => Promise<T>, onOk?: (res: T) => void): Promise<boolean> => {
      setBusy(true);
      try {
        const res = await fn();
        if (res.message) toast(res.message, "success");
        await queryClient.invalidateQueries({ predicate: (q) => q.queryKey[0] === "sales" && q.queryKey[1] !== "me" });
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
