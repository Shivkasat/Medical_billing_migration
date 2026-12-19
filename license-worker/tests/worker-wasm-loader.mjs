// Cloudflare imports static WASM as compiled modules. Match that contract in
// Node tests without changing production password hashing or WASM binaries.
export async function load(url, context, nextLoad) {
  if (url.endsWith(".wasm")) {
    return {
      format: "module", shortCircuit: true,
      source: `import { readFileSync } from "node:fs"; export default new WebAssembly.Module(readFileSync(new URL(${JSON.stringify(url)})));`,
    };
  }
  return nextLoad(url, context);
}
