// README screenshots (P2): add an outing, netted balances, settle up with a
// demo crash on payment 3 (window C), Resume, and the service's own inbox
// showing one request each. Writes docs/images/*.png and fails if any is over
// 300 KB.
//
// Usage, from frontend/:  npm run screenshots
// Like phone-check, it starts its own app (python app.py --demo) with a
// throwaway data folder, here on ports 8110/8111, and drives the installed
// Google Chrome with playwright-core. The helpers below are copied from
// phone-check.mjs, which runs its walk when imported.

import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const PYTHON = join(ROOT, ".venv", "bin", "python");
const OUT = join(ROOT, "docs", "images");
const PORT = 8110;
const BASE = `http://127.0.0.1:${PORT}`;
const INBOX = `http://127.0.0.1:${PORT + 1}/inbox`;
const VIEWER_KEY = "billSplitter.viewerId";
const MAX_BYTES = 300 * 1024;

async function startApp() {
  const dir = mkdtempSync(join(tmpdir(), "screenshots-"));
  const proc = spawn(PYTHON, [join(ROOT, "app.py"), "--db", join(dir, "app.db"),
    "--port", String(PORT), "--service-port", String(PORT + 1), "--demo"],
  { cwd: ROOT, stdio: "ignore" });
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(`${BASE}/api/config`)).ok) return { proc, dir };
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 100));
  }
  proc.kill();
  throw new Error(`the app didn't start on port ${PORT} (is something else using it?)`);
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

async function settle(page) {
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(300);
}

async function newPage(browser, people, phone) {
  const context = await browser.newContext({
    viewport: phone ? { width: 375, height: 812 } : { width: 1280, height: 800 },
    hasTouch: phone, isMobile: phone, deviceScaleFactor: phone ? 2 : 1,
    reducedMotion: "reduce",   // no confetti mid-frame
  });
  await context.addInitScript(([key, value]) => localStorage.setItem(key, value),
    [VIEWER_KEY, String(people.Alex)]);
  return context.newPage();
}

const shots = [];
async function shoot(page, name) {
  await settle(page);
  const path = join(OUT, `${name}.png`);
  await page.screenshot({ path });
  shots.push(path);
  console.log(`✓ ${name}.png`);
}

const button = (page, name) => page.getByRole("button", { name, exact: true }).first();

async function run(browser) {
  const people = Object.fromEntries((await call("/people")).map((p) => [p.name, p.id]));
  const groups = Object.fromEntries((await call("/groups")).map((g) => [g.name, g.id]));
  const gid = groups["Sushi crew"];
  const laptop = await newPage(browser, people, false);
  const phone = await newPage(browser, people, true);

  // 1. Add the sushi outing through the real flow, as DEMO.md section 3 does.
  await laptop.goto(`${BASE}/groups/${gid}`);
  await settle(laptop);
  await button(laptop, "Add an outing").click();
  await laptop.getByLabel("Name").fill("Sushi night");
  await button(laptop, "Next").click();
  await button(laptop, "Import a sample receipt").click();
  await laptop.getByRole("button", { name: /^Sushi dinner/ }).click();
  await laptop.getByLabel("Total printed on the receipt").fill("131.66");
  await button(laptop, "Next").click();
  await settle(laptop);
  await button(laptop, "Next").click();
  await laptop.getByText("Each person's share so far").first().waitFor();
  await shoot(laptop, "add-outing");
  await button(laptop, "Next").click();
  await settle(laptop);
  await button(laptop, "Save outing").click();
  await laptop.getByText("Outing saved!").waitFor();

  // The tacos outing (Casey paid, split by Alex, Casey and Drew) by the API.
  await call(`/groups/${gid}/outings`, { method: "POST", viewer: people.Alex, body: {
    title: "Late-night tacos",
    receipts: [{ label: "Tacos", payer_id: people.Casey, kind: "even", total_cents: 3600,
                 split_evenly_among: [people.Alex, people.Casey, people.Drew] }] } });

  // 2. The hub: netted balances, 6 payments instead of 8.
  await laptop.goto(`${BASE}/groups/${gid}`);
  await laptop.getByText("instead of 8", { exact: false }).first().waitFor();
  await shoot(laptop, "hub");
  await phone.goto(`${BASE}/groups/${gid}`);
  await phone.getByText("instead of 8", { exact: false }).first().waitFor();
  await shoot(phone, "phone-hub");

  // 3. Approve with a demo crash on payment 3 (Drew -> Alex): window C.
  await laptop.goto(`${BASE}/groups/${gid}/settle-up`);
  await settle(laptop);
  const crashChips = laptop.getByRole("radiogroup", { name: "Crash on payment" });
  await crashChips.getByRole("radio", { name: "3", exact: true }).click();
  await crashChips.scrollIntoViewIfNeeded();
  await shoot(laptop, "approve-crash");
  await button(laptop, "Approve and send").click();
  await laptop.waitForURL(/\/settle-ups\/\d+$/);
  await laptop.getByText("Not confirmed").first().waitFor({ timeout: 15000 });
  await laptop.evaluate(() => window.scrollTo(0, 0));
  await shoot(laptop, "status-interrupted");
  await phone.goto(laptop.url());
  await phone.getByText("Not confirmed").first().waitFor();
  await shoot(phone, "phone-interrupted");

  // 4. Resume: the retry reuses payment 3's key; everyone is asked once.
  await button(laptop, "Resume").click();
  await laptop.getByText("Everyone's been asked!").first().waitFor({ timeout: 15000 });
  await laptop.evaluate(() => window.scrollTo(0, 0));
  await shoot(laptop, "status-done");

  // 5. The service's own read-only inbox, the independent witness.
  await laptop.goto(INBOX);
  await laptop.getByText("6 payment requests", { exact: false }).first().waitFor();
  await shoot(laptop, "inbox");
}

mkdirSync(OUT, { recursive: true });
const app = await startApp();
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  await run(browser);
} finally {
  await browser.close();
  stopApp(app);
}
const big = shots.filter((p) => statSync(p).size > MAX_BYTES);
for (const p of shots) console.log(`  ${Math.round(statSync(p).size / 1024)} KB  ${p.slice(ROOT.length + 1)}`);
if (big.length) {
  console.log(`\nOver 300 KB: ${big.map((p) => p.slice(ROOT.length + 1)).join(", ")}`);
  process.exit(1);
}
