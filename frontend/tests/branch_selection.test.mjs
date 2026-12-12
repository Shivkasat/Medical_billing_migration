import assert from "node:assert/strict";
import test from "node:test";

test("a tab keeps the selected branch when another tab changes the old shared preference", async () => {
  const originalWindow = globalThis.window;
  const originalFlag = globalThis.__MEDVERSE_DESKTOP__;
  const preferences = new Map();
  const oldPreferences = new Map([["activeBranchId", "all"]]);
  globalThis.__MEDVERSE_DESKTOP__ = false;
  globalThis.window = {
    localStorage: { getItem: (key) => oldPreferences.get(key) ?? null },
    sessionStorage: {
      getItem: (key) => preferences.get(key) ?? null,
      setItem: (key, value) => preferences.set(key, value),
      removeItem: (key) => preferences.delete(key),
    },
  };
  try {
    const { getActiveBranchId, setActiveBranchId } = await import("../src/lib/branch.ts");
    assert.equal(getActiveBranchId(), null);
    setActiveBranchId(4);
    assert.equal(preferences.get("medverse.tabBranchId"), "4");
    oldPreferences.set("activeBranchId", "7");
    oldPreferences.set("activeBranchId", "all");
    assert.equal(getActiveBranchId(), 4);
    const reloaded = await import("../src/lib/branch.ts?reload");
    assert.equal(reloaded.getActiveBranchId(), 4);
    reloaded.setActiveBranchId(null);
    assert.equal(preferences.has("medverse.tabBranchId"), false);
  } finally {
    globalThis.window = originalWindow;
    globalThis.__MEDVERSE_DESKTOP__ = originalFlag;
  }
});
