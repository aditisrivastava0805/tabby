// @vitest-environment jsdom
//
// P4: the public demo's banner shows only when /api/config says public_demo.

import { act, createElement as h } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import DemoBanner, { DEMO_BANNER_TEXT } from "./components/DemoBanner.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;

beforeEach(() => {
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

async function render(config) {
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => config })));
  await act(async () => root.render(h(DemoBanner)));
  await act(async () => {});
}

test("a public demo shows the banner", async () => {
  await render({ demo: true, inbox_url: "/inbox", public_demo: true });
  const note = container.querySelector("[role=note]");
  expect(note.textContent).toBe(DEMO_BANNER_TEXT);
  expect(DEMO_BANNER_TEXT).toMatch(/resets every night/);
  expect(DEMO_BANNER_TEXT).toMatch(/nothing is sent/);
});

test("the local --demo shows no banner", async () => {
  await render({ demo: true, inbox_url: "/inbox" });
  expect(container.innerHTML).toBe("");
});

test("plain python app.py shows no banner", async () => {
  await render({ demo: false, inbox_url: "/inbox" });
  expect(container.innerHTML).toBe("");
});

test("no banner while the config can't be read", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
  await act(async () => root.render(h(DemoBanner)));
  await act(async () => {});
  expect(container.innerHTML).toBe("");
});
