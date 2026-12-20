// End to end in accounts mode (X2 part 2), against the real Firebase Auth
// emulator. Run from frontend/ with
//
//     npm run e2e:accounts
//
// which is `firebase emulators:exec --only auth --project demo-tabby` around
// this script: firebase-tools (a devDependency) starts the emulator (the Auth
// emulator runs on Node; Java isn't needed) and sets FIREBASE_AUTH_EMULATOR_HOST. "demo-" project ids are
// emulator-only: no real Firebase project is touched.
//
// It starts its own app (.venv/bin/python app.py, accounts mode, ports
// 8200/8201, a throwaway data folder) and drives the installed Google Chrome
// with playwright-core, as check:phone does:
//   1. Alex creates an account (email), finishes signing up, creates a group
//      and adds an outing through the add-outing flow, and makes an invite link.
//   2. Sam creates an account, opens the link (Sign in first, then back to the
//      join page), joins, and sees the group; Sam adds an outing (API, his token).
//   3. Nova signs in with Google (the emulator's own sign-in window), sees no
//      groups, and gets the not-found page (and 404s) for Alex's group.
//   4. Alex settles up and the status page reaches delivered, with no inbox link.
//   5. The new screens (sign in, create account, finish signing up and its
//      name-taken error, join, invalid and already-used invites, the invite
//      link on the hub) pass check:phone's layout checks at 375 and 1280.
// Any mismatch fails the run (exit 1). Screenshots: data/screenshots/accounts-*.
//
// E2E_SKIP_GOOGLE=1 makes Nova use email instead, for a stand-in emulator
// without the Google sign-in window; CI never sets it.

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
const PROJECT = "demo-tabby";
const PORT = 8200;
const BASE = `http://127.0.0.1:${PORT}`;
const EMULATOR = process.env.FIREBASE_AUTH_EMULATOR_HOST;
const SKIP_GOOGLE = process.env.E2E_SKIP_GOOGLE === "1";
const VIEWPORTS = [
  { name: "phone", width: 375, height: 812, touch: true },
  { name: "laptop", width: 1280, height: 800, touch: false },
];

if (!EMULATOR) {
  console.error("FIREBASE_AUTH_EMULATOR_HOST isn't set: run this with `npm run e2e:accounts`,"
    + " which starts the Auth emulator first.");
  process.exit(2);
}

const problems = [];
let step = "start";
function check(ok, message) {
  if (!ok) throw new Error(`${step}: ${message}`);
}
function log(message) {
  console.log(`✓ ${message}`);
}

// --- the app and the emulator -----------------------------------------------------

async function startApp() {
  const dir = mkdtempSync(join(tmpdir(), "e2e-accounts-"));
  const env = { ...process.env, FIREBASE_PROJECT_ID: PROJECT, FIREBASE_AUTH_EMULATOR_HOST: EMULATOR };
  delete env.FIREBASE_API_KEY;       // the emulator needs none (accounts.web_config)
  delete env.FIREBASE_AUTH_DOMAIN;
  const proc = spawn(PYTHON, [join(ROOT, "app.py"), "--db", join(dir, "app.db"),
    "--port", String(PORT), "--service-port", String(PORT + 1)],
  { cwd: ROOT, env, stdio: ["ignore", "ignore", "pipe"] });
  let stderr = "";
  proc.stderr.on("data", (chunk) => { stderr += chunk; });
  for (let i = 0; i < 150; i++) {
    if (proc.exitCode !== null) break;
    try {
      const config = await (await fetch(`${BASE}/api/config`)).json();
      if (!config.accounts) throw new Error(`the app isn't in accounts mode: ${JSON.stringify(config)}`);
      return { proc, dir, config };
    } catch (error) {
      if (error.message.startsWith("the app isn't")) { proc.kill(); throw error; }
    }
    await new Promise((r) => setTimeout(r, 100));
  }
  proc.kill();
  throw new Error(`the app didn't start on port ${PORT}:\n${stderr.slice(-2000)}`);
}

function stopApp({ proc, dir }) {
  proc.kill();
  rmSync(dir, { recursive: true, force: true });
}

async function clearEmulator() {
  const response = await fetch(`http://${EMULATOR}/emulator/v1/projects/${PROJECT}/accounts`,
    { method: "DELETE" });
  if (!response.ok) throw new Error(`couldn't clear the Auth emulator: ${response.status}`);
}

/** An ID token straight from the emulator's REST API, for API checks. */
async function idToken(email, password) {
  const response = await fetch(`http://${EMULATOR}/identitytoolkit.googleapis.com/v1/`
    + "accounts:signInWithPassword?key=emulator-api-key", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password, returnSecureToken: true }) });
  const data = await response.json();
  if (!response.ok) throw new Error(`emulator sign-in for ${email}: ${JSON.stringify(data)}`);
  return data.idToken;
}

async function call(token, path, { method = "GET", body } = {}) {
  const headers = { Authorization: `Bearer ${token}` };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(`${BASE}/api${path}`, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  return { status: response.status, data: await response.json().catch(() => null) };
}

// --- the browser ------------------------------------------------------------------

async function newPage(browser, viewport = VIEWPORTS[1]) {
  const context = await browser.newContext({
    viewport: { width: viewport.width, height: viewport.height },
    hasTouch: viewport.touch, isMobile: viewport.touch, deviceScaleFactor: viewport.touch ? 2 : 1,
  });
  const page = await context.newPage();
  page.setDefaultTimeout(15000);
  page.on("pageerror", (error) => problems.push(`${step}: page error: ${error.message}`));
  return page;
}

const button = (page, name) => page.getByRole("button", { name, exact: true }).first();

async function settle(page) {
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(250);
}

async function seeText(page, text) {
  try {
    await page.getByText(text, { exact: false }).first().waitFor({ state: "visible" });
  } catch {
    await page.screenshot({ path: join(SHOTS, `accounts-failure-${step.replace(/\W+/g, "-")}.png`),
      fullPage: true });
    throw new Error(`${step}: expected to see "${text}" on ${page.url()}`);
  }
}

async function createAccount(page, email, password) {
  await page.goto(`${BASE}/`);
  await seeText(page, "Sign in to see your groups");
  await button(page, "New here? Create an account").click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await button(page, "Create account").click();
  await seeText(page, "What should friends call you?");
}

async function finishSignUp(page, name) {
  await page.getByLabel("Your name").fill(name);
  await button(page, "Continue").click();
}

async function emailSignIn(page, email, password) {
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await button(page, "Sign in").click();
}

/** The emulator's stand-in Google window: add a made-up account and sign in. */
async function googleSignIn(page) {
  const [popup] = await Promise.all([
    page.waitForEvent("popup"),
    button(page, "Continue with Google").click(),
  ]);
  await popup.waitForLoadState();
  await popup.getByRole("button", { name: /add new account/i }).click();
  await popup.getByRole("button", { name: /auto-generate user information/i }).click();
  await popup.getByRole("button", { name: /sign in with google/i }).click();
  await popup.waitForEvent("close", { timeout: 15000 }).catch(() => {});
}

async function layout(page, viewport, name) {
  await settle(page);
  const result = await page.evaluate(audit);
  await page.screenshot({ path: join(SHOTS, `accounts-${viewport.name}-${name}.png`), fullPage: true });
  const found = [];
  if (result.overflow > 0) found.push(`scrolls sideways by ${result.overflow}px`);
  found.push(...result.clipped.map((c) => `cut off: ${c}`));
  found.push(...result.small.map((s) => `small tap target: ${s}`));
  if (name === "sign-in") found.push(...result.hover.map((sel) => `hover outside (hover: hover): ${sel}`));
  problems.push(...found.map((f) => `layout ${viewport.name} ${name}: ${f}`));
  console.log(`${found.length ? "✗" : "✓"} layout ${viewport.name} ${name}${found.length ? ` (${found.length})` : ""}`);
}

// --- the walk ---------------------------------------------------------------------

async function walk(browser, config) {
  check(config.auth_emulator === `http://${EMULATOR}`, `config.auth_emulator is ${config.auth_emulator}`);
  check(config.firebase?.projectId === PROJECT, "config.firebase.projectId");
  check(config.inbox_url === null, "inbox_url should be null in accounts mode");
  const users = {
    alex: { email: "alex@example.com", password: "alex-password" },
    sam: { email: "sam@example.com", password: "sam-password" },
    nova: { email: "nova@example.com", password: "nova-password" },
  };

  // 1. Alex: account, group, outing (the real add-outing flow), invite link.
  step = "Alex signs up";
  const alex = await newPage(browser);
  await createAccount(alex, users.alex.email, users.alex.password);
  check(await alex.getByLabel("Your name").inputValue() === "", "an email account has no name to suggest");
  await finishSignUp(alex, "Alex");
  await seeText(alex, "Your groups");
  await seeText(alex, "You're not in any groups yet");
  check(await alex.locator(".account-menu").textContent().then((t) => t.includes("Alex")),
    "the top bar should name Alex");
  check(await alex.getByText("Viewing as").count() === 0, "no Viewing as in accounts mode");
  log("Alex created an account and finished signing up");

  step = "Alex creates a group and an outing";
  await button(alex, "Add an outing").click();
  await button(alex, "+ Create a group").click();
  await alex.getByLabel("Group name").fill("Taco crew");
  await button(alex, "Create group").click();
  await seeText(alex, "In Taco crew");
  await alex.getByLabel("Name", { exact: true }).fill("Breakfast");
  await button(alex, "Next").click();
  await seeText(alex, "Add the receipt");
  await alex.getByLabel("What's this receipt?").fill("Diner");
  await alex.getByRole("radiogroup", { name: "Who paid?" }).getByRole("radio", { name: /Alex/ }).click();
  await alex.getByRole("radio", { name: "Split evenly", exact: true }).click();
  await alex.getByLabel("Total", { exact: true }).fill("12.00");
  await button(alex, "Next").click();
  await seeText(alex, "Does this look right?");
  await button(alex, "Next").click();
  await seeText(alex, "Who had what?");
  await button(alex, "Everyone").click();
  await button(alex, "Next").click();
  await seeText(alex, "Review and save");
  await button(alex, "Save outing").click();
  await alex.waitForURL(/\/outings\/\d+$/);
  const alexToken = await idToken(users.alex.email, users.alex.password);
  const groups = await call(alexToken, "/groups");
  check(groups.status === 200 && groups.data.length === 1 && groups.data[0].name === "Taco crew",
    `Alex's groups: ${JSON.stringify(groups.data)}`);
  const gid = groups.data[0].id;
  log(`Alex created Taco crew (group ${gid}) and saved Breakfast through the flow`);

  step = "Alex makes an invite link";
  await alex.goto(`${BASE}/groups/${gid}`);
  await seeText(alex, "Breakfast");
  await button(alex, "+ Invite friends").click();
  const link = await alex.locator(".invite-link").inputValue();
  check(link.startsWith(`${BASE}/join/`), `the invite link is ${link}`);
  await seeText(alex, "It works until");
  log("Alex made an invite link");

  // 2. Sam: opens the link signed out, signs up, comes back to Join.
  step = "Sam joins by the link";
  const sam = await newPage(browser);
  await sam.goto(link);
  await seeText(sam, "Sign in to join the group you were invited to.");
  await button(sam, "New here? Create an account").click();
  await sam.getByLabel("Email").fill(users.sam.email);
  await sam.getByLabel("Password").fill(users.sam.password);
  await button(sam, "Create account").click();
  await seeText(sam, "What should friends call you?");
  await finishSignUp(sam, "Sam");
  await seeText(sam, "Join Taco crew?");
  check(sam.url() === link, `Sam should be back on the join page, is on ${sam.url()}`);
  await button(sam, "Join Taco crew").click();
  await sam.waitForURL(`${BASE}/groups/${gid}`);
  await seeText(sam, "Breakfast");
  log("Sam signed up from the link, joined, and sees Taco crew");

  step = "Sam adds an outing";
  const samToken = await idToken(users.sam.email, users.sam.password);
  const people = Object.fromEntries((await call(samToken, "/people")).data.map((p) => [p.name, p.id]));
  check(people.Alex && people.Sam, `Sam should see Alex and Sam: ${JSON.stringify(people)}`);
  const tacos = await call(samToken, `/groups/${gid}/outings`, { method: "POST", body: {
    title: "Tacos", receipts: [{ label: "Tacos", payer_id: people.Sam, kind: "even",
      total_cents: 3600, split_evenly_among: [people.Alex, people.Sam] }] } });
  check(tacos.status === 201, `Sam's outing: ${tacos.status} ${JSON.stringify(tacos.data)}`);
  log("Sam added Tacos");

  // 3. Nova: Google, no groups, and Alex's group doesn't exist for her.
  step = "Nova signs in";
  const nova = await newPage(browser);
  await nova.goto(`${BASE}/`);
  await seeText(nova, "Sign in to see your groups");
  let novaToken = null;
  if (SKIP_GOOGLE) {
    await createAccount(nova, users.nova.email, users.nova.password);
    novaToken = await idToken(users.nova.email, users.nova.password);
  } else {
    await googleSignIn(nova);
    await seeText(nova, "What should friends call you?");
    const suggested = await nova.getByLabel("Your name").inputValue();
    check(suggested.trim() !== "", "a Google account should suggest its name");
  }
  await finishSignUp(nova, "Nova");
  await seeText(nova, "You're not in any groups yet");
  await nova.goto(`${BASE}/groups/${gid}`);
  await seeText(nova, "We couldn't find that group.");
  check(await nova.getByText("Taco crew").count() === 0, "Nova must not see the group's name");
  await nova.goto(`${BASE}/groups/${gid}/settle-up`);
  await seeText(nova, "We couldn't find that group.");
  if (novaToken) {
    for (const path of [`/groups/${gid}`, `/groups/${gid}/balances`, `/groups/${gid}/activity`]) {
      const r = await call(novaToken, path);
      check(r.status === 404, `Nova GET ${path}: ${r.status}`);
    }
    check((await call(novaToken, "/groups")).data.length === 0, "Nova's group list should be empty");
  }
  log(`Nova signed in${SKIP_GOOGLE ? " (email)" : " with Google"}, sees no groups, and gets not-found for Taco crew`);

  // 4. Alex settles up; the status page reaches delivered.
  step = "Alex settles up";
  await alex.goto(`${BASE}/groups/${gid}`);
  await button(alex, "Settle up").click();
  await seeText(alex, "You pay Sam");
  await button(alex, "Approve and send").click();
  await alex.waitForURL(/\/settle-ups\/\d+$/);
  await seeText(alex, "1 of 1 requests delivered");
  await seeText(alex, "Everyone's been asked!");
  check(await alex.locator('a[href$="/inbox"]').count() === 0, "no inbox links in accounts mode");
  const settleUpId = Number(alex.url().split("/").pop());
  const view = await call(alexToken, `/settle-ups/${settleUpId}`);
  check(view.status === 200 && view.data.state === "completed", `settle-up: ${JSON.stringify(view.data)}`);
  const sent = view.data.payments.map((p) => [p.payer.name, p.payee.name, p.amount_cents, p.status]);
  check(JSON.stringify(sent) === JSON.stringify([["Alex", "Sam", 1800, "delivered"]]),
    `payments: ${JSON.stringify(sent)}`);
  check((await call(samToken, `/settle-ups/${settleUpId}`)).status === 200, "Sam can read the settle-up");
  if (novaToken) {
    check((await call(novaToken, `/settle-ups/${settleUpId}`)).status === 404, "Nova can't");
  }
  check((await fetch(`${BASE}/inbox`)).status === 404, "/inbox is off in accounts mode");
  log("Alex settled up: Alex pays Sam $18.00, delivered");
  await Promise.all([alex, sam, nova].map((p) => p.context().close()));
  return { gid, alexToken };
}

/** check:phone's layout checks on the new screens, at 375 and 1280. */
async function walkLayout(browser, viewport, { gid, alexToken }) {
  step = `layout ${viewport.name}`;
  const page = await newPage(browser, viewport);
  await page.goto(`${BASE}/`);
  await seeText(page, "Sign in to see your groups");
  await layout(page, viewport, "sign-in");
  await button(page, "New here? Create an account").click();
  await layout(page, viewport, "create-account");
  await page.getByLabel("Email").fill(`lee-${viewport.name}@example.com`);
  await page.getByLabel("Password").fill("lee-password");
  await button(page, "Create account").click();
  await seeText(page, "What should friends call you?");
  await layout(page, viewport, "finish-sign-up");
  await finishSignUp(page, "Alex");   // taken
  await seeText(page, "Someone already uses the name Alex");
  await layout(page, viewport, "finish-sign-up-taken");
  await finishSignUp(page, `Lee ${viewport.name}`);
  await seeText(page, "You're not in any groups yet");
  await layout(page, viewport, "home-empty");

  const invite = await call(alexToken, `/groups/${gid}/invites`, { method: "POST" });
  check(invite.status === 201, `invite: ${invite.status}`);
  await page.goto(`${BASE}${invite.data.path}`);
  await seeText(page, "Join Taco crew?");
  await layout(page, viewport, "join");
  await page.goto(`${BASE}/join/not-a-real-invite`);
  await seeText(page, "This invite link isn't valid or has expired.");
  await layout(page, viewport, "join-invalid");
  await page.goto(`${BASE}${invite.data.path}`);
  await button(page, "Join Taco crew").click();
  await page.waitForURL(`${BASE}/groups/${gid}`);
  await button(page, "+ Invite friends").click();
  await page.locator(".invite-link").waitFor();
  await layout(page, viewport, "hub-invite");
  await page.goto(`${BASE}${invite.data.path}`);
  await seeText(page, "You're already in Taco crew.");
  await layout(page, viewport, "join-already");
  await button(page, "Sign out").click();
  await seeText(page, "Sign in to see your groups");
  await emailSignIn(page, `lee-${viewport.name}@example.com`, "wrong-password");
  await seeText(page, "don't match");
  await layout(page, viewport, "sign-in-error");
  await page.context().close();
}

mkdirSync(SHOTS, { recursive: true });
await clearEmulator();
const app = await startApp();
const browser = await chromium.launch({ channel: "chrome", headless: true });
let failed = null;
try {
  const world = await walk(browser, app.config);
  for (const viewport of VIEWPORTS) await walkLayout(browser, viewport, world);
} catch (error) {
  failed = error;
} finally {
  await browser.close();
  stopApp(app);
}
console.log(`\nScreenshots: ${SHOTS}`);
if (failed) problems.unshift(failed.stack ?? String(failed));
if (problems.length) {
  console.log(`\n${problems.length} problem${problems.length === 1 ? "" : "s"}:`);
  for (const p of problems) console.log(`  ${p}`);
  process.exit(1);
}
console.log("Accounts mode works end to end against the Auth emulator, and its screens fit at 375 and 1280.");
