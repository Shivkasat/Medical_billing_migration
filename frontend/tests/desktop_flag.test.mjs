import test from "node:test";
import assert from "node:assert/strict";

// S2e: the desktop flag is substituted by Vite; here it is a plain global so the source files can be loaded by node.
async function load(desktop, file) {
  globalThis.__MEDVERSE_DESKTOP__ = desktop;
  return import(`../src/lib/${file}.ts?d=${desktop}`);
}

test("desktop nav has no Website tab, cloud nav keeps it", async () => {
  const d = await load(true, "nav");
  const c = await load(false, "nav");
  assert.equal(d.NAV_TABS.some((t) => t.to === "/website"), false);
  assert.equal(c.NAV_TABS.some((t) => t.to === "/website"), true);
  assert.equal(d.NAV_TABS.length + 1, c.NAV_TABS.length);
});

test("desktop header exclusion list names no panel route, cloud list is unchanged", async () => {
  const d = await load(true, "branch");
  const c = await load(false, "branch");
  assert.deepEqual([...d.NO_BRANCH_HEADER], ["/api/auth", "/api/branches", "/healthz"]);
  assert.deepEqual([...c.NO_BRANCH_HEADER], ["/api/superadmin", "/api/storefront/public", "/api/auth", "/api/branches", "/healthz"]);
});
