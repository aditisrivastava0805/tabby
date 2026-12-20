// Phone check (S-D, decision 138): walk every page at 375x812 and 1280x800 in
// the installed Google Chrome and fail on
//   - horizontal scroll (the page is wider than the window),
//   - content cut off past the right edge (outside a box that scrolls on purpose),
//   - a tap target under 44x44 px (buttons, links, inputs, tabs, chips), except
//     a link inside a sentence (WCAG's inline exception); a link that covers
//     its whole row (.row-link) is measured by its row,
//   - a :hover style outside @media (hover: hover) (decision 143: on a phone a
//     tap leaves it stuck on),
//   - and, on the pages they belong to (phone polish 2): chips that change width
//     when tapped, Everyone outside its item's header row, a share strip that
//     isn't pinned or isn't its fixed two rows (or shows at all on a wide screen), stat tiles in more than one
//     column on a phone, and an Activity row taller than 64px.
// Then (P4) a short walk of the public demo (app.py --public-demo, served by
// waitress): the demo banner shows on every page, fits, and scanning is hidden.
// Screenshots go to data/screenshots/ (git-ignored) to look through by eye.
//
// Usage, from frontend/:  npm run check:phone
// It starts its own app (python app.py --demo) on ports 8100/8101 with a
// throwaway data folder, so a running app on 8000 is untouched. Not part of
// npm test: it needs Chrome and a Python server.

import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { audit } from "./layout-audit.mjs";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const PYTHON = join(ROOT, ".venv", "bin", "python");
const SHOTS = join(ROOT, "data", "screenshots");
const PORT = 8100;
const BASE = `http://127.0.0.1:${PORT}`;
const VIEWER_KEY = "billSplitter.viewerId";
const VIEWPORTS = [
  { name: "phone", width: 375, height: 812, touch: true },
  { name: "laptop", width: 1280, height: 800, touch: false },
];

// --- the app under test ----------------------------------------------------------

async function startApp(mode = "--demo") {
  const dir = mkdtempSync(join(tmpdir(), "phone-check-"));
  const proc = spawn(PYTHON, [join(ROOT, "app.py"), "--db", join(dir, "app.db"),
    "--port", String(PORT), "--service-port", String(PORT + 1), mode],
  { cwd: ROOT, stdio: "ignore" });   // Flask logs every request; not useful here
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(`${BASE}/api/config`)).ok) return { proc, dir };
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 100));
  }
  proc.kill();
  throw new Error("the app didn't start on port 8100 (is something else using it?)");
}

function stopApp({ proc, dir }) {
  proc.kill();
  rmSync(dir, { recursive: true, force: true });
}

async function call(path, { method = "GET", body, viewer } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (viewer) headers["X-Viewer-Id"] = String(viewer);
  const response = await fetch(`${BASE}/api${path}`, {
    method, headers, body: body && JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok) throw new Error(`${method} ${path}: ${response.status} ${JSON.stringify(data)}`);
  return data;
}

/** Sushi crew with the sushi and tacos outings, as the walkthrough has them. */
async function seed() {
  const people = Object.fromEntries((await call("/people")).map((p) => [p.name, p.id]));
  const groups = Object.fromEntries((await call("/groups")).map((g) => [g.name, g.id]));
  const gid = groups["Sushi crew"];
  const alex = people.Alex;
  const sushi = await call(`/samples/sushi_dinner?group_id=${gid}`);
  const sushiOuting = await call(`/groups/${gid}/outings`, {
    method: "POST", viewer: alex, body: { title: "Sushi night", receipts: sushi.receipts } });
  await call(`/groups/${gid}/outings`, { method: "POST", viewer: alex, body: {
    title: "Late-night tacos with a long name to see how it wraps on a phone",
    receipts: [{ label: "Tacos", payer_id: people.Casey, kind: "even", total_cents: 3600,
                 split_evenly_among: [people.Alex, people.Casey, people.Drew] }] } });
  return { people, groups, gid, alex, outingId: sushiOuting.id };
}

async function settleUp(gid, alex) {
  const group = await call(`/groups/${gid}`);
  const outingIds = group.outings.filter((o) => o.status === "open").map((o) => o.id);
  const settle = await call(`/groups/${gid}/settle-ups`, { method: "POST", viewer: alex,
    body: { client_key: `phone-check-${Date.now()}`, outing_ids: outingIds } });
  for (let i = 0; i < 100; i++) {
    const view = await call(`/settle-ups/${settle.id}`);
    if (view.state === "completed") return view;
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error("the settle-up didn't finish");
}

/** Pizza night, settled with a demo crash on payment 1 (decision 55), so its
 *  status page shows Resume. */
async function interruptedSettleUp(people, groups, alex) {
  const gid = groups["Pizza night"];
  await call(`/groups/${gid}/outings`, { method: "POST", viewer: alex, body: {
    title: "Pizza", receipts: [{ label: "Pizza", payer_id: alex, kind: "even", total_cents: 3000,
      split_evenly_among: [alex, people.Bob, people.Cam] }] } });
  const group = await call(`/groups/${gid}`);
  const settle = await call(`/groups/${gid}/settle-ups`, { method: "POST", viewer: alex, body: {
    client_key: `phone-check-crash-${Date.now()}`, crash_on_step: 1,
    outing_ids: group.outings.filter((o) => o.status === "open").map((o) => o.id) } });
  for (let i = 0; i < 100; i++) {
    if ((await call(`/settle-ups/${settle.id}`)).state === "interrupted") return settle.id;
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error("the demo crash didn't interrupt the settle-up");
}

// --- what is checked on each page --------------------------------------------------

/** Step 4 (phone polish 2). Runs in the page; returns a list of problems. */
function auditWhoHad(phone) {
  const found = [];
  const cards = [...document.querySelectorAll(".card")].filter((c) => c.querySelector(".item-title"));
  if (cards.length === 0) found.push("no item cards");
  for (const card of cards) {
    const title = card.querySelector(".item-title");
    const everyone = [...card.querySelectorAll("button")].find((b) => b.textContent === "Everyone");
    if (!title || !everyone) { found.push("an item card has no title or no Everyone"); continue; }
    const t = title.getBoundingClientRect();
    const e = everyone.getBoundingClientRect();
    if (e.bottom <= t.top || e.top >= t.bottom) {
      found.push(`Everyone isn't on the header row of "${title.textContent}"`);
    }
  }
  const strip = document.querySelector(".share-strip");
  if (!phone) {
    // At 720px and up the footer is inline, right under the full card (decision 142).
    if (strip && strip.getClientRects().length > 0) found.push("the share strip shows on a wide screen");
  } else if (!strip) found.push("no share strip");
  else {
    const bar = strip.closest(".step-footer");
    if (!bar || getComputedStyle(bar).position !== "fixed") found.push("the share strip isn't in the pinned bar");
    const rows = strip.querySelector(".strip-people");
    if (rows) {
      const want = 88;   // two 44px rows (app.css .strip-people)
      if (Math.abs(rows.getBoundingClientRect().height - want) > 1) {
        found.push(`the share strip is ${Math.round(rows.getBoundingClientRect().height)}px, not its two rows (${want}px)`);
      }
    }
    const more = strip.querySelector(".strip-more");
    if (more) {
      const m = more.getBoundingClientRect();
      if (m.width < 43.5 || m.height < 43.5) found.push(`the strip's … is ${Math.round(m.width)}x${Math.round(m.height)}`);
    }
  }
  return found;
}

/** The hub's Insights on a phone: the stat tiles are one column. */
function auditInsights() {
  const lefts = new Set([...document.querySelectorAll(".stat")]
    .map((s) => Math.round(s.getBoundingClientRect().left)));
  return lefts.size > 1 ? [`stat tiles are in ${lefts.size} columns`] : [];
}

/** The hub's Activity: a linked row with one line of text is at most 64px tall. */
function auditActivity() {
  const found = [];
  for (const link of document.querySelectorAll(".activity-line a")) {
    const range = document.createRange();
    range.selectNodeContents(link);
    const lines = new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size;
    if (lines > 1) continue;   // the text wraps: taller is fine
    const h = link.closest(".line").getBoundingClientRect().height;
    if (h > 64) found.push(`activity row "${link.textContent.slice(0, 30)}" is ${Math.round(h)}px tall`);
  }
  return found;
}

// --- the walk ------------------------------------------------------------------

async function settle(page) {
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(250);
}

async function clickText(page, role, name) {
  await page.getByRole(role, { name, exact: true }).first().click();
  await settle(page);
}

async function walk(browser, viewport) {
  const app = await startApp();
  const problems = [];
  try {
    const { people, groups, gid, alex, outingId } = await seed();
    const context = await browser.newContext({
      viewport: { width: viewport.width, height: viewport.height },
      hasTouch: viewport.touch, isMobile: viewport.touch, deviceScaleFactor: viewport.touch ? 2 : 1,
    });
    // Viewing as Alex unless the walk switches someone in (Kai, below).
    await context.addInitScript(([key, value]) => {
      if (!localStorage.getItem(key)) localStorage.setItem(key, value);
    }, [VIEWER_KEY, String(alex)]);
    const page = await context.newPage();

    // Item 3: tapping a chip doesn't change its width (it's tapped back after).
    const chipWidths = async () => {
      const found = [];
      const chips = page.locator(".card .chips .chip");
      const count = Math.min(await chips.count(), 6);
      for (let i = 0; i < count; i++) {
        const chip = chips.nth(i);
        const before = (await chip.boundingBox()).width;
        await chip.click();
        const after = (await chip.boundingBox()).width;
        await chip.click();
        if (Math.abs(after - before) > 0.5) {
          found.push(`chip "${(await chip.textContent()).trim()}" is ${Math.round(before)}px, ${Math.round(after)}px when tapped`);
        }
      }
      await settle(page);
      return found;
    };

    const check = async (name) => {
      await settle(page);
      const result = await page.evaluate(audit);
      await page.screenshot({ path: join(SHOTS, `${viewport.name}-${name}.png`), fullPage: true });
      const found = [];
      if (result.overflow > 0) found.push(`scrolls sideways by ${result.overflow}px`);
      found.push(...result.clipped.map((c) => `cut off: ${c}`));
      found.push(...result.small.map((s) => `small tap target: ${s}`));
      if (name === "home") found.push(...result.hover.map((sel) => `hover outside (hover: hover): ${sel}`));
      if (name === "flow-4") {
        found.push(...await page.evaluate(auditWhoHad, viewport.touch));
        found.push(...await chipWidths());
      }
      if (name === "hub-insights" && viewport.touch) found.push(...await page.evaluate(auditInsights));
      if (name.includes("activity")) found.push(...await page.evaluate(auditActivity));
      problems.push(...found.map((f) => `${viewport.name} ${name}: ${f}`));
      console.log(`${found.length ? "✗" : "✓"} ${viewport.name} ${name}${found.length ? ` (${found.length})` : ""}`);
    };
    const visit = async (path, name) => { await page.goto(BASE + path); await check(name); };
    // One-handed (decision 140): the button's bar is fixed to the screen and
    // its bottom edge is on screen, near the bottom, without scrolling.
    const pinned = async (label, name) => {
      const button = page.getByRole("button", { name: label, exact: true });
      const fixed = await button.evaluate((el) => {
        const bar = el.closest(".step-footer");
        return Boolean(bar) && getComputedStyle(bar).position === "fixed";
      });
      const box = await button.boundingBox();
      const bottom = box ? box.y + box.height : -1;
      if (!fixed || bottom > viewport.height || bottom < viewport.height - 100) {
        problems.push(`${viewport.name} ${name}: ${label} isn't pinned to the bottom of the screen`);
      }
    };

    await visit("/", "home");
    await page.locator(".viewer-button").click();
    await check("viewing-as-menu");
    await page.keyboard.press("Escape");

    for (const tab of ["outings", "history", "insights", "activity"]) {
      await visit(`/groups/${gid}${tab === "outings" ? "" : `?tab=${tab}`}`, `hub-${tab}`);
    }
    await visit(`/outings/${outingId}`, "outing-detail");

    // The edit flow opens on review; Back walks steps 4, 3, 2 and 1.
    await visit(`/outings/${outingId}/edit`, "flow-5-review");
    for (const step of [4, 3, 2, 1]) {
      await clickText(page, "button", "Back");
      await check(`flow-${step}`);
      if (step === 2 && (await call("/scan")).scanner) {
        // Decision 141: the camera on a phone, one Scan receipt on a laptop.
        const want = viewport.touch ? ["Take a photo", "Choose a photo"] : ["Scan receipt"];
        for (const label of want) {
          if (!await page.getByRole("button", { name: label, exact: true }).isVisible()) {
            problems.push(`${viewport.name} flow-2: no "${label}" button`);
          }
        }
      }
    }
    await page.goto(`${BASE}/outings/new`);
    await check("flow-1-new");
    await clickText(page, "button", "+ Create a group");
    await check("flow-1-create-group");
    await page.evaluate(() => sessionStorage.removeItem("billSplitter.outingDraft"));

    await visit(`/groups/${gid}/settle-up`, "approve");
    if (viewport.touch) await pinned("Approve and send", "approve");
    const settled = await settleUp(gid, alex);
    await call(`/settle-ups/${settled.id}/payments/1/paid`, { method: "PUT", viewer: alex });
    await visit(`/settle-ups/${settled.id}`, "status");
    await visit(`/groups/${gid}`, "hub-after-settle-up");
    await visit(`/groups/${gid}?tab=activity`, "hub-activity-after");
    const crashed = await interruptedSettleUp(people, groups, alex);
    await visit(`/settle-ups/${crashed}`, "status-interrupted");
    if (viewport.touch) await pinned("Resume", "status-interrupted");

    // P5: Requests to you. Alex is owed, so his list is empty; Blair owes.
    await visit("/requests", "requests-empty");
    await page.evaluate(([key, value]) => localStorage.setItem(key, value),
      [VIEWER_KEY, String(people.Blair)]);
    await visit("/requests", "requests");
    if (!await page.getByText("You owe", { exact: false }).first().isVisible()) {
      problems.push(`${viewport.name} requests: Blair has no request row`);
    }

    // Roommates, as Kai: sample history and its sample pills.
    await page.evaluate(([key, value]) => localStorage.setItem(key, value),
      [VIEWER_KEY, String(people.Kai)]);
    await visit(`/groups/${groups.Roommates}?tab=activity`, "roommates-activity");
    await visit(`/groups/${groups.Roommates}?tab=insights`, "roommates-insights");
    await visit(`/groups/${groups.Roommates}?tab=history`, "roommates-history");
    await context.close();
  } finally {
    stopApp(app);
  }
  return problems;
}

/** P4: the public demo. Every page has the banner, it fits, and step 2 has no
 *  scan buttons (decision 113: scanning is off). */
async function walkPublic(browser, viewport) {
  const app = await startApp("--public-demo");
  const problems = [];
  try {
    const { gid, alex, outingId } = await seed();
    const context = await browser.newContext({
      viewport: { width: viewport.width, height: viewport.height },
      hasTouch: viewport.touch, isMobile: viewport.touch, deviceScaleFactor: viewport.touch ? 2 : 1,
    });
    await context.addInitScript(([key, value]) => localStorage.setItem(key, value),
      [VIEWER_KEY, String(alex)]);
    const page = await context.newPage();
    // Step 2 (the edit flow opens on review; Back to 4, 3, 2): no scan buttons.
    await page.goto(`${BASE}/outings/${outingId}/edit`);
    for (let i = 0; i < 3; i++) await clickText(page, "button", "Back");
    if (!await page.getByRole("heading", { name: "Add the receipt" }).isVisible()) {
      problems.push(`public ${viewport.name}: didn't reach step 2`);
    }
    if ((await call("/scan")).scanner !== null) problems.push(`public ${viewport.name}: /api/scan offers a scanner`);
    for (const label of ["Scan receipt", "Take a photo", "Choose a photo"]) {
      if (await page.getByRole("button", { name: label, exact: true }).count()) {
        problems.push(`public ${viewport.name}: a "${label}" button`);
      }
    }
    const settled = await settleUp(gid, alex);
    const pages = [["/", "home"], [`/groups/${gid}`, "hub"], [`/outings/${outingId}`, "outing-detail"],
      ["/outings/new", "flow-1-new"], [`/settle-ups/${settled.id}`, "status"]];
    for (const [path, name] of pages) {
      await page.goto(BASE + path);
      await settle(page);
      const found = [];
      const banner = page.locator(".demo-banner");
      if (!await banner.isVisible()) found.push("no demo banner");
      else if (!/resets every night/.test(await banner.textContent())) found.push("the banner text is wrong");
      const result = await page.evaluate(audit);
      if (result.overflow > 0) found.push(`scrolls sideways by ${result.overflow}px`);
      found.push(...result.clipped.map((c) => `cut off: ${c}`));
      found.push(...result.small.map((s) => `small tap target: ${s}`));
      await page.screenshot({ path: join(SHOTS, `public-${viewport.name}-${name}.png`), fullPage: true });
      problems.push(...found.map((f) => `public ${viewport.name} ${name}: ${f}`));
      console.log(`${found.length ? "✗" : "✓"} public ${viewport.name} ${name}${found.length ? ` (${found.length})` : ""}`);
    }
    await context.close();
  } finally {
    stopApp(app);
  }
  return problems;
}

mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: true });
const problems = [];
try {
  for (const viewport of VIEWPORTS) problems.push(...await walk(browser, viewport));
  for (const viewport of VIEWPORTS) problems.push(...await walkPublic(browser, viewport));
} finally {
  await browser.close();
}
console.log(`\nScreenshots: ${SHOTS}`);
if (problems.length) {
  console.log(`\n${problems.length} problem${problems.length === 1 ? "" : "s"}:`);
  for (const p of problems) console.log(`  ${p}`);
  process.exit(1);
}
console.log("No horizontal scroll, nothing cut off, every tap target at least 44x44.");
