#!/usr/bin/env node
/*
 * Device and display-setting check for a running dev server (E13-11).
 *
 * It signs in, visits the main pages under emulated phones, 200 percent zoom,
 * largest text, reduced motion and forced colours, and reports:
 *   - sideways overflow,
 *   - clipped text,
 *   - form fields under 16 px (iOS Safari zooms the page when one is focused).
 * It prints nothing for a page that is clean. A non-zero exit means findings.
 * It cannot stand in for a real device or screen reader: docs/accessibility-qa.md.
 *
 * Needs Playwright with Chromium (`npm i -g playwright`, then NODE_PATH set to
 * `npm root -g`). Settings come from the environment:
 *   QA_BASE      server root          (default http://localhost:8000)
 *   QA_USER      username to sign in  (required)
 *   QA_PASSWORD  its password         (required)
 *   QA_RANKING   slug of a ranking the user owns    (optional)
 *   QA_MODEL     slug of a predictive model         (optional)
 */
const { chromium, devices } = require("playwright");

const BASE = process.env.QA_BASE || "http://localhost:8000";
const USER = process.env.QA_USER;
const PASSWORD = process.env.QA_PASSWORD;
if (!USER || !PASSWORD) {
  console.error("Set QA_USER and QA_PASSWORD.");
  process.exit(2);
}

const PAGES = ["/", "/leaderboards/", "/rankings/", "/accounts/invites/", "/search/?q=a"];
if (process.env.QA_RANKING) {
  PAGES.push(`/r/${process.env.QA_RANKING}/`, `/rankings/${process.env.QA_RANKING}/edit/`);
}
if (process.env.QA_MODEL) PAGES.push(`/models/${process.env.QA_MODEL}/`);

// Each entry is a browser context; `text` is a root font size in percent.
const SETTINGS = {
  "iPhone 15": { ...devices["iPhone 15"] },
  "iPhone 15 landscape": { ...devices["iPhone 15 landscape"] },
  "Pixel 7": { ...devices["Pixel 7"] },
  "Pixel 7 landscape": { ...devices["Pixel 7 landscape"] },
  "320 px wide (400% zoom)": { viewport: { width: 320, height: 640 } },
  "640 px wide (200% zoom)": { viewport: { width: 640, height: 800 } },
  "200% text": { viewport: { width: 360, height: 800 }, text: 200 },
  "reduced motion": { viewport: { width: 360, height: 800 }, reducedMotion: "reduce" },
  "forced colours": { viewport: { width: 360, height: 800 }, forcedColors: "active" },
};

/** Runs in the page and returns a list of problems. */
function probe() {
  const problems = [];
  const root = document.documentElement;
  const width = root.clientWidth;
  if (root.scrollWidth > width + 1) {
    problems.push(`sideways overflow ${root.scrollWidth} > ${width}`);
    // Name the elements that stick out, ignoring ones inside a scroll box.
    [...document.querySelectorAll("body *")]
      .filter(
        (e) =>
          e.getBoundingClientRect().right > width + 1 &&
          !e.closest("[class*=overflow-x-auto]") &&
          getComputedStyle(e).position !== "fixed",
      )
      .slice(0, 4)
      .forEach((e) => problems.push(`  sticks out: <${e.tagName.toLowerCase()} class="${e.className}">`));
  }
  for (const e of document.querySelectorAll("body *")) {
    const style = getComputedStyle(e);
    if (!e.offsetParent && style.position !== "fixed") continue;
    const hidden = (v) => v === "hidden" || v === "clip";
    const visuallyHidden = /sr-only/.test(String(e.className));
    const hasText = e.textContent.trim() !== "";
    if (!visuallyHidden && hasText && e.clientWidth > 0 && hidden(style.overflowX) && e.scrollWidth > e.clientWidth + 1) {
      problems.push(`text clipped sideways in <${e.tagName.toLowerCase()}>: ${e.textContent.trim().slice(0, 30)}`);
    }
    if (!visuallyHidden && hasText && e.tagName !== "CANVAS" && e.clientHeight > 0 && hidden(style.overflowY) && e.scrollHeight > e.clientHeight + 1) {
      problems.push(`text clipped vertically in <${e.tagName.toLowerCase()}>: ${e.textContent.trim().slice(0, 30)}`);
    }
    const textField =
      ["INPUT", "SELECT", "TEXTAREA"].includes(e.tagName) && !["hidden", "checkbox", "radio", "range"].includes(e.type);
    if (textField && parseFloat(style.fontSize) < 16) {
      problems.push(`field under 16 px (iOS zooms on focus): ${e.outerHTML.slice(0, 70)}`);
    }
  }
  return problems;
}

(async () => {
  const browser = await chromium.launch();
  let found = 0;
  for (const [label, { text, ...options }] of Object.entries(SETTINGS)) {
    const context = await browser.newContext({ ...options, bypassCSP: true });
    const page = await context.newPage();
    await page.goto(`${BASE}/accounts/login/`);
    await page.fill("input[name=username]", USER);
    await page.fill("input[name=password]", PASSWORD);
    await page.click("button[type=submit]:visible");
    await page.waitForLoadState("networkidle");
    console.log(`## ${label}`);
    for (const path of PAGES) {
      await page.goto(BASE + path);
      await page.waitForLoadState("networkidle");
      if (text) await page.addStyleTag({ content: `html{font-size:${text}% !important}` });
      const problems = await page.evaluate(probe);
      found += problems.length;
      if (problems.length) console.log(`${path}\n  ${problems.join("\n  ")}`);
    }
    await context.close();
  }
  await browser.close();
  console.log(found ? `\n${found} finding(s).` : "\nNo findings.");
  process.exit(found ? 1 : 0);
})();
