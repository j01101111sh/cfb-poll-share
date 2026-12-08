/**
 * Build configuration for the TypeScript and Tailwind bundle.
 *
 * Vite only strips types here; `npm run typecheck` (tsc --noEmit) does the
 * checking, because TypeScript 7.0 ships without a programmatic API. The
 * output goes to static/dist/ with hashed names and a manifest.json that the
 * Django `frontend` template tags read. See docs/adr/0001-frontend-build-with-vite.md.
 */
import { gzipSync } from "node:zlib";
import { fileURLToPath } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import { defineConfig, type Plugin } from "vite";

/** Repository root, so manifest keys read like "frontend/src/main.ts". */
const root = fileURLToPath(new URL(".", import.meta.url));

/** Entry points, by manifest key. Add new pages' entries here. */
const entries: readonly string[] = [
  "frontend/src/main.ts",
  "frontend/src/chart.ts",
  "frontend/src/styles/main.css",
];

/** Patterns a strict CSP (E3-03) would block, checked in every emitted file. */
const forbidden: readonly { readonly pattern: RegExp; readonly reason: string }[] = [
  { pattern: /url\(\s*["']?data:/i, reason: "a data: URL inlined into CSS" },
  { pattern: /\beval\s*\(/, reason: "a call to eval()" },
  { pattern: /\bnew\s+Function\s*\(/, reason: "a call to new Function()" },
];

/** Gzipped size limit for the every-page script bundle (ADR 0004). */
const MAIN_BUNDLE_BUDGET_BYTES = 20 * 1024;

/** Gzipped size limit for the chart entry, Chart.js included (ADR 0004). */
const CHART_BUNDLE_BUDGET_BYTES = 65 * 1024;

/** Entry names with a gzipped size budget, by the budget in bytes. */
const ENTRY_BUDGETS: Readonly<Record<string, number>> = {
  main: MAIN_BUNDLE_BUDGET_BYTES,
  chart: CHART_BUNDLE_BUDGET_BYTES,
};

/**
 * Fails the build if any output would need an inline or unsafe CSP source.
 *
 * Vite never writes HTML here (Django renders it), so the risks are inlined
 * assets and dynamic code evaluation in a dependency.
 */
function cspSafeOutput(): Plugin {
  return {
    name: "csp-safe-output",
    apply: "build",
    generateBundle(_options, bundle) {
      for (const output of Object.values(bundle)) {
        if (output.fileName.endsWith(".html")) {
          this.error(`${output.fileName}: HTML output is not allowed; Django renders pages.`);
        }
        const source =
          output.type === "chunk"
            ? output.code
            : typeof output.source === "string"
              ? output.source
              : "";
        const budget = output.type === "chunk" && output.isEntry ? ENTRY_BUDGETS[output.name] : undefined;
        if (output.type === "chunk" && budget !== undefined) {
          const size = gzipSync(output.code).length;
          if (size > budget) {
            this.error(
              `${output.fileName} is ${size} bytes gzipped, over the ${budget} byte budget (ADR 0004).`,
            );
          }
        }
        for (const { pattern, reason } of forbidden) {
          if (pattern.test(source)) {
            this.error(`${output.fileName} contains ${reason}, which the CSP forbids.`);
          }
        }
      }
    },
  };
}

export default defineConfig({
  root,
  // Relative URLs keep CSS asset references working under any STATIC_URL.
  base: "./",
  publicDir: false,
  plugins: [tailwindcss(), cspSafeOutput()],
  build: {
    outDir: "static/dist",
    emptyOutDir: true,
    manifest: "manifest.json",
    assetsDir: "assets",
    // Never inline assets as data: URLs; the CSP allows files from 'self' only.
    assetsInlineLimit: 0,
    // The polyfill is injected as extra code; every supported browser has modulepreload.
    modulePreload: { polyfill: false },
    target: "es2022",
    rolldownOptions: {
      input: entries.map((entry) => fileURLToPath(new URL(entry, import.meta.url))),
    },
  },
});
