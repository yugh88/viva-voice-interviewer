import http from "node:http"; import fs from "node:fs"; import path from "node:path";
// Regenerate: in a folder with @excalidraw/utils and @playwright/test installed, copy these three
// files in and run `node run.mjs <repo>/docs/diagrams`. Edit the scenes in diagrams.js.
import { chromium } from "@playwright/test";
const root = process.cwd(); const outDir = process.argv[2];
const types = { ".js": "text/javascript", ".html": "text/html", ".ttf": "font/ttf", ".woff2": "font/woff2" };
const srv = http.createServer((q, r) => { const p = path.join(root, decodeURIComponent(q.url.split("?")[0])); fs.readFile(p, (e, d) => { if (e) { r.writeHead(404); r.end(); return; } r.writeHead(200, { "content-type": types[path.extname(p)] ?? "application/octet-stream" }); r.end(d); }); }).listen(4717);
const b = await chromium.launch({ channel: "chrome", headless: true });
const p = await b.newPage();
p.on("pageerror", (e) => console.log("pageerror", e.message)); p.on("console", (m) => m.type() === "error" && console.log("console", m.text().slice(0, 300)));
await p.goto("http://localhost:4717/page.html");
await p.waitForFunction(() => window.__out, null, { timeout: 60000 });
const out = await p.evaluate(() => window.__out);
fs.mkdirSync(outDir, { recursive: true });
for (const [n, v] of Object.entries(out)) {
  fs.writeFileSync(path.join(outDir, `${n}.svg`), v.svg);
  fs.writeFileSync(path.join(outDir, `${n}.excalidraw`), JSON.stringify(v.scene, null, 2));
  const pg = await b.newPage(); await pg.setContent(`<body style="margin:0">${v.svg}</body>`); const el = await pg.$("svg"); await el.screenshot({ path: path.join(root, `${n}.png`) }); await pg.close();
  console.log(n, (v.svg.length / 1024).toFixed(0) + "KB");
}
await b.close(); srv.close();
