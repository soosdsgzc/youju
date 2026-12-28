import { build } from "vite";
import { createHash } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
const dir = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const logo = await readFile(resolve(dir, "public/noema.png"), "base64");
const result = await build({
  root: dir,
  configFile: false,
  envDir: false,
  publicDir: false,
  resolve: { alias: { "/noema.png": resolve(dir, "public/noema.png") } },
  build: {
    write: false,
    cssCodeSplit: false,
    modulePreload: false,
    assetsInlineLimit: 500000,
    target: "es2022",
    rolldownOptions: {
      input: resolve(dir, "demo/main.tsx"),
      output: { format: "iife", codeSplitting: false },
    },
  },
});
const out = (Array.isArray(result) ? result[0] : result).output;
const js = out.filter((x) => x.type === "chunk");
const styles = out.filter((x) => x.fileName.endsWith(".css"));
if (js.length !== 1 || styles.length !== 1 || out.length !== 2)
  throw Error("Unexpected output. Review the single-file bundle.");
const css = styles[0].source.replaceAll(
  "/noema.png",
  "data:image/png;base64," + logo,
);
const script = js[0].code.replace(/<\/script/gi, "<\\/script");
if (
  /fetch\(|XMLHttpRequest|\/api\/|\/Users\/|localhost|127\.0\.0\.1|APIEX_|YOUJU_ENABLE_MODEL/.test(
    script,
  )
)
  throw Error("The demo must not include the server or request code.");
const digest = createHash("sha256").update(script).digest("base64");
const html =
  `<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-` +
  digest +
  `'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'; object-src 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="referrer" content="no-referrer">
<meta name="theme-color" content="#fffcf8">
<title>NOEMA 有据 · 任务核对台｜公开示例</title>
<meta name="description" content="18 日能上线吗？对照两条原话，确认三处任务变更，导出可继续使用的交接表。只用公开样例，无需账号和密钥。">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 40 40'%3E%3Crect width='40' height='40' rx='10' fill='%2328201d'/%3E%3Cpath d='M10 20l7 7 13-14' stroke='%23ffb183' fill='none' stroke-width='4'/%3E%3C/svg%3E">
<style>` +
  css +
  `</style></head><body>
<div id="root"></div><noscript>请启用 JavaScript，体验有据的本地示例。</noscript>
<script>` +
  script +
  `</script>
</body></html>
`;
await writeFile(resolve(dir, "../index.html"), html);
console.log("Standalone demo", Buffer.byteLength(html), "bytes");
