// Copies MediaPipe's vision WASM runtime into public/ so it is served from our own origin.
import { cpSync, existsSync, mkdirSync } from "node:fs";

const src = "node_modules/@mediapipe/tasks-vision/wasm";
const dest = "public/mediapipe";
if (existsSync(src)) {
  mkdirSync(dest, { recursive: true });
  for (const f of ["vision_wasm_internal.js", "vision_wasm_internal.wasm", "vision_wasm_nosimd_internal.js", "vision_wasm_nosimd_internal.wasm"]) {
    if (existsSync(`${src}/${f}`)) cpSync(`${src}/${f}`, `${dest}/${f}`);
  }
}
