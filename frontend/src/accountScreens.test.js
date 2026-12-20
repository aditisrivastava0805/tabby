// @vitest-environment jsdom
//
// X2 part 2: the accounts-mode screens, with Firebase replaced by a fake
// (firebase.js is the only module that imports the SDK). Sign in replaces
// "Who are you?", Finish signing up asks for a name once, Sign out replaces
// Viewing as, members get Invite friends, and /join/<token> joins.

import { act, createElement as h } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App.jsx";
import { VIEWER_KEY } from "./viewer.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const fake = vi.hoisted(() => ({ user: null, listeners: [], auth: null }));
vi.mock("./firebase.js", () => ({
  startAuth: () => {
    fake.auth = {
      onChange: (cb) => { fake.listeners.push(cb); cb(fake.user); return () => {}; },
      token: vi.fn(async (force) => (fake.user ? (force ? "fresh" : "tok") : null)),
      google: vi.fn(async () => {}),
      signIn: vi.fn(async () => {}),
      createAccount: vi.fn(async () => {}),
      signOut: vi.fn(async () => { fake.user = null; fake.listeners.forEach((cb) => cb(null)); }),
    };
    return fake.auth;
  },
}));

const SAM = { id: 3, name: "Sam" };
const ALEX = { id: 1, name: "Alex" };
let routes;
let root;
let container;
let fetchMock;

function reply(status, data) {
  return { ok: status < 400, status, json: async () => data };
}

beforeEach(() => {
  fake.user = null;
  fake.listeners = [];
  fake.auth = null;
  routes = {
    "GET /api/config": [200, { demo: false, inbox_url: null, accounts: true,
      firebase: { apiKey: "k", authDomain: "d", projectId: "demo-tabby" } }],
    "GET /api/me": [200, SAM],
    "GET /api/people": [200, [SAM]],
    "GET /api/people/3/groups": [200, []],
  };
  fetchMock = vi.fn(async (url, init) => {
    const found = routes[`${init?.method ?? "GET"} ${url}`];
    if (!found) return reply(404, { error: "Not found" });
    const [status, data] = typeof found === "function" ? found(init) : found;
    return reply(status, data);
  });
  vi.stubGlobal("fetch", fetchMock);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  localStorage.clear();
  vi.unstubAllGlobals();
});

const flush = async () => {
  for (let i = 0; i < 5; i++) await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
};

async function open(path) {
  await act(async () => {
    root.render(h(MemoryRouter, { initialEntries: [path] }, h(App)));
  });
  await flush();
}

const text = () => container.textContent;
const buttons = () => [...container.querySelectorAll("button")].map((b) => b.textContent);
const button = (name) => [...container.querySelectorAll("button")].find((b) => b.textContent === name);
const calls = (method, url) => fetchMock.mock.calls.filter(
  ([u, init]) => u === url && (init?.method ?? "GET") === method);

async function signInAs(uid) {
  fake.user = { uid };
  await act(async () => { fake.listeners.forEach((cb) => cb(fake.user)); });
  await flush();
}

test("signed out: Sign in instead of Who are you, and no Viewing as", async () => {
  localStorage.setItem(VIEWER_KEY, "1");   // left over from Viewing-as mode: ignored
  await open("/");
  expect(text()).toContain("Sign in to see your groups");
  expect(text()).not.toContain("Who are you?");
  expect(text()).not.toContain("Viewing as");
  expect(buttons()).toContain("Continue with Google");
  expect(buttons()).not.toContain("Sign out");
  expect(calls("GET", "/api/people")).toHaveLength(0);   // nothing is asked before sign-in
  await act(async () => button("Continue with Google").click());
  expect(fake.auth.google).toHaveBeenCalledTimes(1);
});

test("a Firebase error is shown in words; closing the Google window says nothing", async () => {
  await open("/");
  fake.auth.google.mockRejectedValueOnce({ code: "auth/popup-closed-by-user" });
  await act(async () => button("Continue with Google").click());
  expect(container.querySelector("[role=alert]")).toBeNull();
  fake.auth.signIn.mockRejectedValueOnce({ code: "auth/invalid-credential" });
  await act(async () => container.querySelector("form").requestSubmit());
  expect(container.querySelector("[role=alert]").textContent).toContain("don't match");
});

test("signed in: requests carry the token, never X-Viewer-Id; Sign out in the top bar", async () => {
  localStorage.setItem(VIEWER_KEY, "1");
  fake.user = { uid: "sam-uid" };
  await open("/");
  expect(text()).toContain("Your groups");
  expect(text()).toContain("open an invite link a friend sent you");
  expect(container.querySelector(".account-menu").textContent).toContain("Sam");
  const [, init] = calls("GET", "/api/people/3/groups")[0];
  expect(init.headers).toEqual({ Authorization: "Bearer tok" });
  await act(async () => button("Sign out").click());
  await flush();
  expect(fake.auth.signOut).toHaveBeenCalledTimes(1);
  expect(text()).toContain("Sign in to see your groups");
});

test("Finish signing up: the suggested name, a kind 409, then the app", async () => {
  routes["GET /api/me"] = [404, { error: "Finish signing up", suggested_name: "Sam Lee" }];
  let tries = 0;
  routes["POST /api/me"] = () => (++tries === 1
    ? [409, { error: "Someone already uses the name Sam Lee. Try adding an initial." }]
    : [201, SAM]);
  fake.user = { uid: "sam-uid" };
  await open("/");
  expect(text()).toContain("What should friends call you?");
  const input = container.querySelector("input");
  expect(input.value).toBe("Sam Lee");
  await act(async () => container.querySelector("form").requestSubmit());
  await flush();
  expect(text()).toContain("Try adding an initial.");
  expect(input.getAttribute("aria-invalid")).toBe("true");
  await act(async () => container.querySelector("form").requestSubmit());
  await flush();
  expect(text()).toContain("Your groups");
  expect(JSON.parse(calls("POST", "/api/me")[1][1].body)).toEqual({ name: "Sam Lee" });
});

test("an invite link asks to sign in first, then comes back to Join", async () => {
  routes["GET /api/invites/tok123"] = [200, { group: { id: 9, name: "Tacos" }, member_count: 2,
    expires_at: "2026-12-26T21:00:00+00:00", already_member: false }];
  routes["POST /api/invites/tok123/accept"] = [200, { joined: true, group: { id: 9 } }];
  await open("/join/tok123");
  expect(text()).toContain("Sign in to join the group you were invited to.");
  await signInAs("sam-uid");
  expect(text()).toContain("Join Tacos?");
  expect(text()).toContain("2 people so far");
  await act(async () => button("Join Tacos").click());
  await flush();
  expect(calls("POST", "/api/invites/tok123/accept")).toHaveLength(1);
});

test("an invite you already used, and one that expired", async () => {
  routes["GET /api/invites/mine"] = [200, { group: { id: 9, name: "Tacos" }, member_count: 2,
    expires_at: "2026-12-26T21:00:00+00:00", already_member: true }];
  fake.user = { uid: "sam-uid" };
  await open("/join/mine");
  expect(text()).toContain("You're already in Tacos.");
  expect(container.querySelector('a[href="/groups/9"]').textContent).toBe("Open Tacos");
  act(() => root.unmount());
  root = createRoot(container);
  routes["GET /api/invites/old"] = [404, { error: "This invite link isn't valid or has expired." }];
  await open("/join/old");
  expect(text()).toContain("This invite link isn't valid or has expired. Ask someone in the group");
});

const GROUP = { id: 4, name: "Tacos", members: [ALEX, SAM], outings: [] };
const BALANCES = { group: { id: 4, name: "Tacos" }, unsettled_outing_count: 0, people: [],
  payments: [], payments_if_settled_separately_count: 0, unfinished_settle_up: null, settle_ups: [] };

test("members get Invite friends with a link to copy; no not-a-member note", async () => {
  routes["GET /api/groups/4"] = [200, GROUP];
  routes["GET /api/groups/4/balances"] = [200, BALANCES];
  routes["POST /api/groups/4/invites"] = [201, { token: "t", path: "/join/t", group_id: 4,
    expires_at: "2026-12-26T21:00:00+00:00" }];
  fake.user = { uid: "sam-uid" };
  await open("/groups/4");
  expect(text()).not.toContain("switch Viewing as");
  await act(async () => button("+ Invite friends").click());
  await flush();
  expect(container.querySelector(".invite-link").value).toBe(`${window.location.origin}/join/t`);
  expect(text()).toContain("It works until");
  expect(buttons()).toContain("Copy link");
});

test("a group you're not in is the normal not-found page", async () => {
  routes["GET /api/groups/4"] = [404, { error: "No such group" }];
  routes["GET /api/groups/4/balances"] = [404, { error: "No such group" }];
  fake.user = { uid: "nova-uid" };
  await open("/groups/4");
  expect(text()).toContain("We couldn't find that group.");
  expect(text()).not.toContain("Viewing as");
});

test("Viewing-as mode: no Firebase, the picker as before, no join page", async () => {
  routes["GET /api/config"] = [200, { demo: false, inbox_url: "/inbox" }];
  routes["GET /api/people"] = [200, [ALEX, SAM]];
  await open("/");
  expect(fake.auth).toBeNull();
  expect(text()).toContain("Who are you?");
  act(() => root.unmount());
  root = createRoot(container);
  await open("/join/tok");
  expect(text()).toContain("This page doesn't exist.");
  expect(fake.auth).toBeNull();
});
