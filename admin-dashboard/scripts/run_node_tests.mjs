// Portable `npm test`: finds every tests/**/*.test.mjs itself (no shell glob, so it behaves the same in cmd.exe, PowerShell and bash on every Node version)
// and runs them with the built-in runner: node --test <files>.  Usage: node scripts/run_node_tests.mjs [extra node --test flags]
import { readdirSync, statSync } from "node:fs";
import { join, dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const testsDir = join(root, "tests");

function walk(dir) {
  const out = [];
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) out.push(...walk(p));
    else if (name.endsWith(".test.mjs")) out.push(p);
  }
  return out;
}

// The tests import .ts files directly: Node must strip the types itself. Node 22.18 and newer do it by default, 22.6 to 22.17 need a flag, older Node cannot.
const nodeVersion = process.env.FAKE_NODE_VERSION || process.versions.node;   // FAKE_NODE_VERSION only exists to test this message
const [major, minor] = nodeVersion.split(".").map(Number);
if (major < 22 || (major === 22 && minor < 6)) {
  console.error(`npm test needs Node 22 or newer (22.18+ recommended); this is Node ${nodeVersion}. Install Node 22 LTS from nodejs.org, open a NEW terminal, then run npm test again.`);
  process.exit(1);
}
const stripFlag = major === 22 && minor < 18 ? ["--experimental-strip-types"] : [];

const files = walk(testsDir).sort();
if (files.length === 0) {
  console.error(`No *.test.mjs files found under ${testsDir}`);
  process.exit(1);
}
const r = spawnSync(process.execPath, ["--test", ...stripFlag, ...process.argv.slice(2), ...files], { cwd: root, stdio: "inherit" });
process.exit(r.status === null ? 1 : r.status);
