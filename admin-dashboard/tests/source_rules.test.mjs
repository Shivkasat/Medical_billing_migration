import test from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, dirname, resolve, relative } from "node:path";
import { fileURLToPath } from "node:url";

// Rules for the admin dashboard source (it holds a session token that can revoke licences): checked as text, so a careless edit fails the test, not a review.
const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
function walk(dir) {
  return readdirSync(dir).flatMap((n) => { const p = join(dir, n); return statSync(p).isDirectory() ? walk(p) : /\.(ts|tsx)$/.test(n) ? [p] : []; });
}
const files = walk(join(root, "src")).map((p) => ({ rel: relative(root, p).replaceAll("\\", "/"), text: readFileSync(p, "utf8") }));
const strip = (t) => t.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");

test("there are source files to check", () => assert.ok(files.length >= 10));

for (const [name, re] of [["localStorage", /localStorage/], ["cookies", /document\.cookie/], ["innerHTML", /innerHTML|dangerouslySetInnerHTML/], ["eval", /\beval\s*\(|new Function\s*\(/],
                          ["console output (could print a token)", /console\.(log|debug|info|dir)/], ["window.open", /window\.open/], ["an external http(s) address", /https?:\/\//],
                          ["a token in a URL", /[?&](token|session|key)=/]]) {
  test(`no ${name} anywhere in src`, () => {
    const hits = files.filter((f) => re.test(strip(f.text))).map((f) => f.rel);
    assert.deepEqual(hits, []);
  });
}

test("only lib/api.ts talks to the server and only it touches sessionStorage", () => {
  assert.deepEqual(files.filter((f) => /\bfetch\s*\(/.test(strip(f.text))).map((f) => f.rel), ["src/lib/api.ts"]);
  assert.deepEqual(files.filter((f) => /sessionStorage/.test(strip(f.text))).map((f) => f.rel), ["src/lib/api.ts"]);
});

test("the token goes only into the Authorization header and requests are never cached", () => {
  const api = files.find((f) => f.rel === "src/lib/api.ts").text;
  assert.match(api, /Authorization: `Bearer \$\{s\.token\}`/);
  assert.match(api, /cache: "no-store"/);
  assert.equal((strip(api).match(/Bearer/g) ?? []).length, 1);
  assert.deepEqual(files.filter((f) => f.rel !== "src/lib/api.ts" && /\.token\b/.test(strip(f.text))).map((f) => f.rel), []);     // no other file reads the token
});

test("every page that writes is guarded by the role helper, not by a hidden button alone", () => {
  for (const page of ["Licences", "Customers", "Releases"]) {
    const t = files.find((f) => f.rel === `src/pages/${page}.tsx`).text;
    assert.match(t, /canWrite\(role, "(owner|support)"\)/, page);
  }
});

test("the dashboard never offers to promote, sign or upload a release", () => {
  const all = files.map((f) => strip(f.text)).join("\n");
  assert.doesNotMatch(all, /\b(get|post|patch|api)\s*(<[^>]*>)?\(\s*[`"'][^`"']*(promote|channel|upload|sign)/i);   // no request to such a path
  assert.doesNotMatch(all, /promote\s*\(|PutObject|private[_ ]key/i);
});

test("the base path matches where the licence server mounts it", () => {
  assert.match(readFileSync(join(root, "vite.config.ts"), "utf8"), /base: "\/admin-ui\/"/);
});
