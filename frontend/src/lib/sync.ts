// Desktop sync helpers (local-first step S5e). Pure functions, no React, no flag: node --test loads this file directly.
// The API is backend/app/sync/factory.py (/api/sync/*). Only the DESKTOP bundle ever calls it (see App.tsx / AppLayout.tsx).

export interface SyncStatus {
  mode: string;
  agent_running: boolean;
  device_code: string | null;
  registered: boolean;
  blocked: string | null;
  pending_events: number;
  parked_events: number;
  last_push_at: string | null;
  last_pull_at: string | null;
  inbox_waiting: number;
  inbox_waiting_upgrade: number;
  inbox_failed: number;
  conflicts_open: number;
  document_conflicts_pending?: number;
  onboarding_state: string | null;
  onboarding_role: string | null;
  merge: { id: number; state: string; approved_by: string | null; held_events: number } | null;
  recovery: { needed: string | null; server_own_events: string | null };
  last_error: { event: string; detail: string | null; at: string } | null;
  last_integrity_check: { state: string; at: string; entity_mismatches: number; ledger_differences: number; counter_mismatches: number } | null;
  maintenance_last_at: string | null;
  numbering?: { last?: string | null; format?: string | null } | null;
}

export type Level = "success" | "warning" | "danger" | "info";
export interface Summary { level: Level; headline: string; detail: string }

const BLOCK_TEXT: Record<string, string> = {
  device_revoked: "This computer was removed from the shop's sync by the owner.",
  licence_expired: "The licence is not valid, so syncing is paused.",
  tenant_suspended: "The shop's sync is suspended on the server.",
  device_id_taken: "This computer's identity is already used by another computer.",
};

/** One honest sentence about where this computer stands. Order = what the owner must look at first. */
export function summarize(s: SyncStatus): Summary {
  if (s.blocked) return { level: "danger", headline: "Sync is stopped", detail: BLOCK_TEXT[s.blocked] ?? `Reason: ${s.blocked}.` };
  if (s.recovery?.needed) return { level: "danger", headline: "Recovery needed", detail: "This computer's data looks older than what the cloud holds for it. Follow the recovery steps below before billing." };
  if (s.onboarding_state && s.onboarding_state !== "live") return { level: "info", headline: "Setting up", detail: `Joining the shop's sync: step "${s.onboarding_state}".` };
  if (!s.registered) return { level: "warning", headline: "Not connected yet", detail: s.last_error?.detail ?? "This computer has not registered with the sync server yet." };
  if (s.parked_events > 0 || s.inbox_failed > 0) return { level: "warning", headline: "Some changes are stuck", detail: `${s.parked_events} to send and ${s.inbox_failed} received could not be processed. See "Stuck changes" below.` };
  if (s.conflicts_open > 0) return { level: "warning", headline: "Edits to look at", detail: `${s.conflicts_open} change${s.conflicts_open === 1 ? " was" : "s were"} made on two computers at once. The newer edit is in use; both values are kept on record.` };
  if (s.pending_events > 0 || s.inbox_waiting > 0) return { level: "info", headline: "Syncing", detail: `${s.pending_events} waiting to be sent, ${s.inbox_waiting} waiting to be applied.` };
  if (!s.agent_running) return { level: "warning", headline: "Sync is not running", detail: "The background sync is off. Use Sync now, or restart the app." };
  return { level: "success", headline: "In sync", detail: "Everything on this computer has been sent and everything from the other computers has been applied." };
}

export function ago(iso: string | null | undefined, now: Date): string {
  if (!iso) return "never";
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return iso;
  const s = Math.max(0, Math.round((now.getTime() - t) / 1000));
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

export interface CloudDevice {
  device_code: string; label: string | null; status: string; health: "ok" | "behind" | "silent" | "revoked"; app_version: string | null;
  last_seen_at: string | null; pending_events: number | null; lag_events: number | null; this_device?: boolean;
}
export const HEALTH_LABEL: Record<string, { text: string; level: Level }> = {
  ok: { text: "In step", level: "success" },
  behind: { text: "Catching up", level: "warning" },
  silent: { text: "Not seen lately", level: "warning" },
  revoked: { text: "Removed", level: "danger" },
};
export function lagText(d: CloudDevice): string {
  if (d.lag_events === null || d.lag_events === undefined) return "—";
  return d.lag_events === 0 ? "none" : `${d.lag_events} change${d.lag_events === 1 ? "" : "s"} behind`;
}
/** Devices of the store, this computer first, then by code. */
export function orderDevices(list: CloudDevice[]): CloudDevice[] {
  return [...list].sort((a, b) => Number(!!b.this_device) - Number(!!a.this_device) || a.device_code.localeCompare(b.device_code));
}

export interface IntegrityReport {
  state: "match" | "mismatch" | "inconclusive";
  entities: Record<string, { local: number; cloud: number; match: boolean; only_local_count?: number; only_cloud_count?: number; only_local?: string[]; only_cloud?: string[] }>;
  ledger: { local_movements: number; cloud_movements: number; local_qty_total: number; cloud_qty_total: number; movements_match: boolean; products_match: boolean; difference_count: number;
            differences: { product_uuid: string; name: string | null; cloud_ledger: number; local_ledger: number; local_counter: number | null }[] };
  counters: { mismatch_count: number; mismatches: { product_uuid: string; name: string | null; local_counter: number; local_ledger: number }[] };
  transport: { server_last_seq: number; pull_cursor: number; behind_events: number; pending_events: number; parked_events: number; inbox_not_applied: number };
  notes: string[];
  checked_at: string;
}
export const ENTITY_LABEL: Record<string, string> = {
  product: "Medicines", product_batch: "Batches", product_category: "Categories", customer: "Customers", customer_contact: "Customer contacts", doctor: "Doctors",
  manufacturer: "Manufacturers", supplier: "Stockists", branch: "Branches", sale: "Sales and refunds", purchase_bill: "Purchase bills", purchase: "Purchase lines",
  purchase_return: "Purchase returns", stock_transfer: "Stock transfers", expense: "Expenses",
};
export function integritySummary(r: IntegrityReport): Summary {
  const bad = Object.entries(r.entities).filter(([, v]) => !v.match);
  const parts: string[] = [];
  if (bad.length) parts.push(`${bad.map(([k]) => ENTITY_LABEL[k] ?? k).join(", ")} differ from the cloud`);
  if (!r.ledger.movements_match || !r.ledger.products_match) parts.push(`stock history differs for ${r.ledger.difference_count} medicine${r.ledger.difference_count === 1 ? "" : "s"}`);
  if (r.counters.mismatch_count) parts.push(`${r.counters.mismatch_count} stock count${r.counters.mismatch_count === 1 ? "" : "s"} do not match the stock history on this computer`);
  if (r.state === "match") return { level: "success", headline: "Matches the cloud", detail: "Every list and the stock history on this computer agree with the cloud." };
  if (r.state === "inconclusive") return { level: "warning", headline: "Not conclusive yet", detail: `${parts.join("; ")}. This computer is not fully in step yet; sync, then check again.` };
  return { level: "danger", headline: "Differences found", detail: `${parts.join("; ")}. Nothing was changed.` };
}

export interface MergeReport {
  state?: string | null; id?: number; held_events?: number;
  report?: { risky?: unknown[]; conflicts?: unknown[]; matches?: Record<string, number>; new?: Record<string, number>; documents?: Record<string, number> } | null;
}
/** Two plain counts for the approval screen. The owner approves ONLY after reading the lists. */
export function mergeCounts(m: MergeReport): { risky: number; conflicts: number } {
  return { risky: m.report?.risky?.length ?? 0, conflicts: m.report?.conflicts?.length ?? 0 };
}
export function canApproveMerge(m: MergeReport): boolean {
  return m.state === "reported";
}

export const RECOVERY_STEPS = [
  { key: "assess", label: "1. Check this computer", help: "Counts what this computer has against what the cloud holds for it." },
  { key: "verify", label: "2. Verify with the cloud", help: "Pulls the missing history and proves it matches. Nothing is changed yet." },
  { key: "confirm", label: "3. Confirm", help: "Only after you have checked the result: lets this computer bill again." },
] as const;

/** Keep only digits and letters of a pasted device id; the server expects a UUID. */
export function cleanDeviceId(raw: string): string {
  return raw.trim().replace(/[^0-9a-fA-F-]/g, "").toLowerCase();
}
export function looksLikeUuid(s: string): boolean {
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(s);
}

/** Plain rows for a result object (assess / verify / confirm / retry): numbers and short texts as they are, lists as "N items", nested objects skipped. */
export function resultRows(o: Record<string, unknown> | null | undefined): [string, string][] {
  if (!o) return [];
  const out: [string, string][] = [];
  for (const [k, v] of Object.entries(o)) {
    const label = k.replace(/_/g, " ");
    if (v === null || v === undefined) continue;
    if (Array.isArray(v)) out.push([label, `${v.length} item${v.length === 1 ? "" : "s"}`]);
    else if (typeof v === "object") continue;
    else out.push([label, String(v)]);
  }
  return out;
}

export const ONBOARDING_LABEL: Record<string, string> = {
  unpaired: "Waiting for the pairing code", paired: "Pairing code accepted", registered: "Registered with the sync server", backed_up: "Backup of this computer taken",
  reported: "Merge report ready: waiting for the owner", approved: "Approved: publishing", live: "Live",
};
