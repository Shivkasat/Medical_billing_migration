// Desktop "last update result" helpers (local-first step S6b). Pure functions, no React, no flag: node --test loads this file directly.
// The API is backend/app/desktop/update_gate.py (GET /api/update/last-result). The updater program writes the file; this page only shows it.

export type UpdateState = "none" | "up_to_date" | "update_available" | "success" | "deferred" | "failed_no_change" | "rolled_back" | "rollback_failed" | "needs_manual";

// S6c: what `medverse_updater check` found (updates/available.json), sent next to the last result by GET /api/update/last-result. Only present when it is newer than the running version.
export interface UpdateAvailable {
  version: string;
  installed_version?: string | null;
  channel?: string | null;
  notes?: string | null;
  released_at?: string | null;
  checked_at?: string | null;
}

export interface UpdateResult {
  state: UpdateState | string;
  from_version?: string | null;
  to_version?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  message?: string | null;
  rolled_back?: boolean | null;
  log_file?: string | null;
  available?: UpdateAvailable | null;
}

export type Tone = "success" | "info" | "warning" | "danger" | "secondary";

const TEXT: Record<string, { title: string; tone: Tone; hint: string }> = {
  none: { title: "No update has been run on this computer yet.", tone: "secondary", hint: "When a new version is released, the Medverse updater will show its result here." },
  up_to_date: { title: "Medverse is up to date.", tone: "success", hint: "" },
  update_available: { title: "A new version is available.", tone: "info", hint: "Run the Medverse updater when the shop is quiet." },
  success: { title: "The last update worked.", tone: "success", hint: "" },
  deferred: { title: "The last update was postponed.", tone: "info", hint: "Medverse was busy. Nothing was changed; the updater will try again." },
  failed_no_change: { title: "The last update did not start.", tone: "warning", hint: "Nothing on this computer was changed. Your data is safe." },
  rolled_back: { title: "The last update failed and was undone.", tone: "warning", hint: "The previous version is running again with your data from before the update. Tell support." },
  rollback_failed: { title: "The last update failed and could not be undone automatically.", tone: "danger", hint: "Do not reinstall. Your safety backup is kept. Contact support now." },
  needs_manual: { title: "This version has to be updated by hand.", tone: "warning", hint: "Download the full installer from the website and run it over the old one; your data is kept." },
};

export function describeResult(r: UpdateResult | null | undefined): { title: string; tone: Tone; hint: string } {
  const key = r?.state ?? "none";
  // An unknown state is shown as a warning with the raw state, never as success.
  return TEXT[key] ?? { title: `Unknown update state: ${String(key)}`, tone: "warning", hint: "" };
}

export function needsAttention(r: UpdateResult | null | undefined): boolean {
  const t = describeResult(r).tone;
  return t === "danger" || (t === "warning" && r?.state !== "failed_no_change");
}

export function versionLine(r: UpdateResult | null | undefined): string {
  if (!r?.from_version && !r?.to_version) return "";
  if (r.state === "success") return `${r.from_version ?? "?"} → ${r.to_version ?? "?"}`;
  return `installed ${r.from_version ?? "?"}, offered ${r.to_version ?? "?"}`;
}

// S6c: the one-line strip above the tabs. Never says "install": updating is always started by a person from the Start menu (D20 G).
export function availableBanner(r: UpdateResult | null | undefined): { text: string } | null {
  const a = r?.available;
  if (!a || typeof a.version !== "string" || !a.version.trim()) return null;
  if (r?.state === "rollback_failed") return null; // the danger message of the Updates page matters more than a new version
  return { text: `A new version of Medverse (${a.version.trim()}) is available. When the shop is quiet, open "Check for updates" from the Windows Start menu.` };
}

export function releaseNotes(r: UpdateResult | null | undefined): string {
  return (r?.available?.notes ?? "").trim();
}
