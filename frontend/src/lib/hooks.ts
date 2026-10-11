import { useEffect, useState } from "react";
import { errorMessage } from "./api";
import { useToast } from "../ui/Toast";

/** Value that follows `value` after `ms` of quiet — the legacy search boxes reload 280 ms after the last keystroke. */
export function useDebounced<T>(value: T, ms = 280): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const h = window.setTimeout(() => setV(value), ms);
    return () => window.clearTimeout(h);
  }, [value, ms]);
  return v;
}

/** Legacy api() toasted every failed request; do the same for a react-query result. */
export function useToastOnError(q: { isError: boolean; error: unknown }): void {
  const toast = useToast();
  useEffect(() => {
    if (q.isError) toast(errorMessage(q.error), "error");
  }, [q.isError, q.error, toast]);
}
