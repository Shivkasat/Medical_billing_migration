import { readFile, mkdir, writeFile, readdir, lstat, unlink } from "node:fs/promises";

const root = new URL("../", import.meta.url);
const source = await readFile(new URL("node_modules/hash-wasm/dist/index.esm.js", root), "utf8");
const vendor = new URL("vendor/", root);
await mkdir(vendor, { recursive: true });
const imports = [];
const entries = [];
// Argon2 uses BLAKE2b internally. Keep both unmodified upstream binaries;
// importing only the Argon2 module breaks real password hashing/verification.
const required = new Set(["argon2", "blake2b"]);
const found = new Set();
const pattern = /var name([^ =]*) = "([^"]+)";\s*var data\1 = "([^"]+)";/g;
for (const match of source.matchAll(pattern)) {
  const [, , name, data] = match;
  if (!required.has(name)) continue;
  if (found.has(name)) throw new Error(`Duplicate upstream WASM module: ${name}`);
  found.add(name);
  const index = imports.length;
  await writeFile(new URL(`${name}.wasm`, vendor), Buffer.from(data, "base64"));
  imports.push(`import wasm${index} from "./${name}.wasm";`);
  entries.push(`${JSON.stringify(name)}:wasm${index}`);
}
if (found.size !== required.size || !source.includes("WebAssembly.compile(asm.buffer)")) {
  throw new Error("hash-wasm layout changed. Review its static Worker adaptation.");
}
const exportPattern = /^export \{[^\n]+\};$/m;
if (!exportPattern.test(source)) throw new Error("hash-wasm exports changed; review adaptation.");
const adapted = source
  .replace("WebAssembly.compile(asm.buffer)", "Promise.resolve(staticModules[binary.name])")
  .replace(exportPattern, "export { argon2Verify, argon2id };");
await writeFile(new URL("static-hash.mjs", vendor), imports.join("\n") + "\nconst staticModules={" + entries.join(",") + "};\n" + adapted);
await writeFile(new URL("LICENSE.hash-wasm", vendor), await readFile(new URL("node_modules/hash-wasm/LICENSE", root)));
// Only the old generator's exact filenames are obsolete. Leave unrelated
// vendor files and licences alone; do not follow links during cleanup.
for (const name of await readdir(vendor)) {
  if (!/^module\d+\.wasm$/.test(name)) continue;
  const file = new URL(name, vendor);
  const info = await lstat(file);
  if (!info.isFile() || info.isSymbolicLink()) throw new Error("Unsafe obsolete WASM path.");
  await unlink(file);
}
console.log(`Prepared ${entries.length} static WASM modules for Cloudflare.`);
