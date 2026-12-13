// Copies the onnxruntime-web WebAssembly runtime into public/ort so the
// browser loads it from our own origin (no third-party CDN at runtime).
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const dist = dirname(require.resolve("onnxruntime-web/wasm"));
const out = join(process.cwd(), "public", "ort");
mkdirSync(out, { recursive: true });
for (const f of ["ort-wasm-simd-threaded.wasm", "ort-wasm-simd-threaded.mjs"]) copyFileSync(join(dist, f), join(out, f));
console.log("copied onnxruntime-web wasm to public/ort");
