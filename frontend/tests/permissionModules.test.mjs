import test from "node:test";
import assert from "node:assert/strict";
import { setModuleChecked, summarizeModule } from "../src/lib/permissionModules.ts";

const inv = ["inventory.view", "inventory.add", "inventory.edit", "inventory.delete"];
const bill = ["billing.view", "billing.create"];

test("none / some / all are derived from children", () => {
  assert.deepEqual(summarizeModule(inv, new Set()), { state: "none", selected: 0, total: 4 });
  assert.equal(summarizeModule(inv, new Set(["inventory.view"])).state, "some");
  assert.deepEqual(summarizeModule(inv, new Set(inv)), { state: "all", selected: 4, total: 4 });
});

test("manually ticking every child makes the parent 'all'", () => {
  let s = new Set();
  for (const c of inv) s = setModuleChecked(s, [c], true);
  assert.equal(summarizeModule(inv, s).state, "all");
});

test("select all / deselect all only touch that module", () => {
  const start = new Set(["billing.view", "inventory.view"]);
  const on = setModuleChecked(start, inv, true);
  assert.deepEqual([...on].sort(), [...inv, "billing.view"].sort());
  const off = setModuleChecked(on, inv, false);
  assert.deepEqual([...off], ["billing.view"]);
  assert.equal(summarizeModule(bill, off).state, "some");
});

test("input set is not mutated; unknown codes elsewhere survive", () => {
  const start = new Set(["x.y"]);
  setModuleChecked(start, inv, true);
  assert.deepEqual([...start], ["x.y"]);
});

test("empty module is 'none'", () => {
  assert.equal(summarizeModule([], new Set()).state, "none");
});
