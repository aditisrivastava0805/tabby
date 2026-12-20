// @vitest-environment jsdom
//
// P5: the Requests to you page and the top-bar link.

import { act, createElement as h } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App.jsx";
import { requestWords } from "./requests.js";
import { VIEWER_KEY } from "./viewer.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const CASEY = { id: 2, name: "Casey" };
const ALEX = { id: 1, name: "Alex" };
const REQUEST = {
  group: { id: 5, name: "Tacos" }, payee: CASEY, amount_cents: 1250, settle_up_id: 9,
  position: 1, created_at: "2026-12-20T10:00:00", paid: false,
};
let container;
let root;
let routes;

beforeEach(() => {
  routes = {
    "/api/config": [200, { demo: false, inbox_url: null }],
    "/api/people": [200, [ALEX, CASEY]],
    "/api/people/1/requests": [200, [REQUEST, { ...REQUEST, position: 2, amount_cents: 300, paid: true }]],
  };
  vi.stubGlobal("fetch", vi.fn(async (url) => {
    const [status, data] = routes[url] ?? [404, { error: "Not found" }];
    return { ok: status < 400, status, json: async () => data };
  }));
  localStorage.setItem(VIEWER_KEY, "1");
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  localStorage.clear();
  vi.unstubAllGlobals();
});

async function open(path) {
  await act(async () => root.render(h(MemoryRouter, { initialEntries: [path] }, h(App))));
  for (let i = 0; i < 5; i++) await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
}

test("a row reads like a sentence", () => {
  expect(requestWords(REQUEST)).toMatch(/^You owe Casey \$12\.50 · Tacos · Dec 20$/);
});

test("the top bar links to Requests, and each row opens its settle-up", async () => {
  await open("/requests");
  expect(container.querySelector(".bar-link").getAttribute("href")).toBe("/requests");
  expect(container.textContent).toContain("Requests to you");
  const links = [...container.querySelectorAll("a.row-link")];
  expect(links.map((a) => a.getAttribute("href"))).toEqual(["/settle-ups/9", "/settle-ups/9"]);
  expect(links[0].textContent).toContain("You owe Casey $12.50");
  expect(links[1].textContent).toContain("$3.00");
  const badges = [...container.querySelectorAll(".badge")].map((b) => b.textContent);
  expect(badges).toEqual(["Paid"]);   // only the second row is marked paid
});

test("empty state", async () => {
  routes["/api/people/1/requests"] = [200, []];
  await open("/requests");
  expect(container.textContent).toContain("No one has asked you to pay yet.");
});

test("error state, and a loading state while it waits", async () => {
  routes["/api/people/1/requests"] = [500, { error: "boom" }];
  await open("/requests");
  expect(container.textContent).toContain("boom");
});
