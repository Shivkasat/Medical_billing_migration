// Pure helpers behind the module-level "Select all" checkbox of the role editor (pages/RolesPane.tsx).
// The parent state is ALWAYS derived from the child permission codes; it is never stored and never saved.

export type ModuleSelection = "none" | "some" | "all";

export interface ModuleSummary {
  state: ModuleSelection;
  selected: number;
  total: number;
}

/** How many of this module's permission codes are in `checked`, and the resulting parent state. */
export function summarizeModule(codes: readonly string[], checked: ReadonlySet<string>): ModuleSummary {
  const total = codes.length;
  const selected = codes.reduce((n, c) => n + (checked.has(c) ? 1 : 0), 0);
  const state: ModuleSelection = selected === 0 ? "none" : selected === total ? "all" : "some";
  return { state, selected, total };
}

/** New set with every code of ONE module selected / cleared. Codes of other modules are never touched. */
export function setModuleChecked(checked: ReadonlySet<string>, codes: readonly string[], on: boolean): Set<string> {
  const next = new Set(checked);
  for (const c of codes) {
    if (on) next.add(c);
    else next.delete(c);
  }
  return next;
}
