import { readFile, mkdir, writeFile } from "node:fs/promises";

const root = new URL("../", import.meta.url);
const source = await readFile(new URL("node_modules/hash-wasm/dist/index.esm.js", root), "utf8");
const vendor = new URL("vendor/", root);
await mkdir(vendor, { recursive: true });
const imports = [];
const entries = [];
const pattern = /var name([^ =]*) = "([^"]+)";\s*var data\1 = "([^"]+)";/g;
for (const match of source.matchAll(pattern)) {
  const [, , name, data] = match;
  const index = imports.length;
  await writeFile(new URL(`module${index}.wasm`, vendor), Buffer.from(data, "base64"));
  imports.push(`import wasm${index} from "./module${index}.wasm";`);
  entries.push(`${JSON.stringify(name)}:wasm${index}`);
}
if (!entries.length || !source.includes("WebAssembly.compile(asm.buffer)")) {
  throw new Error("hash-wasm layout changed. Review its static Worker adaptation.");
}
const adapted = source.replace("WebAssembly.compile(asm.buffer)", "Promise.resolve(staticModules[binary.name])");
await writeFile(new URL("static-hash.mjs", vendor), imports.join("\n") + "\nconst staticModules={" + entries.join(",") + "};\n" + adapted);
await writeFile(new URL("LICENSE.hash-wasm", vendor), await readFile(new URL("node_modules/hash-wasm/LICENSE", root)));
console.log(`Prepared ${entries.length} static WASM modules for Cloudflare.`);
