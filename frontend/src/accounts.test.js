// X2 part 2: in accounts mode every request carries the Firebase ID token,
// never X-Viewer-Id; a 401 gets one fresh token and one retry, then Sign in.

import { afterEach, describe, expect, test, vi } from "vitest";
import {
  authHeaders, expiryWords, getSession, inviteLink, joiningFrom, peopleWords, setSession,
  signInErrorText, withToken,
} from "./accounts.js";
import { api } from "./api.js";

const answer = (status, data = {}) => ({ ok: status < 400, status, json: async () => data });

function session(tokens = ["t1", "t2"]) {
  const s = { calls: [], signedOut: vi.fn() };
  s.token = vi.fn(async (force) => { s.calls.push(force); return force ? tokens[1] : tokens[0]; });
  return s;
}

afterEach(() => {
  setSession(null);
  vi.unstubAllGlobals();
});

describe("authHeaders", () => {
  test("a bearer token and JSON, no X-Viewer-Id", () => {
    expect(authHeaders(true, "abc")).toEqual({ "Content-Type": "application/json",
      Authorization: "Bearer abc" });
    expect(authHeaders(false, "abc")).toEqual({ Authorization: "Bearer abc" });
    expect(authHeaders(false, null)).toEqual({});
  });
});

describe("withToken", () => {
  test("one request when the token works", async () => {
    const s = session();
    const attempt = vi.fn(async () => ({ response: answer(200) }));
    await withToken(s, attempt);
    expect(attempt.mock.calls).toEqual([["t1"]]);
    expect(s.calls).toEqual([false]);
    expect(s.signedOut).not.toHaveBeenCalled();
  });

  test("a 401 refreshes the token once and retries once", async () => {
    const s = session();
    const attempt = vi.fn()
      .mockResolvedValueOnce({ response: answer(401) })
      .mockResolvedValueOnce({ response: answer(200), data: "ok" });
    const result = await withToken(s, attempt);
    expect(result.data).toBe("ok");
    expect(attempt.mock.calls).toEqual([["t1"], ["t2"]]);
    expect(s.calls).toEqual([false, true]);
    expect(s.signedOut).not.toHaveBeenCalled();
  });

  test("a second 401 sends the person to Sign in, with no third try", async () => {
    const s = session();
    const attempt = vi.fn(async () => ({ response: answer(401) }));
    const result = await withToken(s, attempt);
    expect(result.response.status).toBe(401);
    expect(attempt).toHaveBeenCalledTimes(2);
    expect(s.signedOut).toHaveBeenCalledTimes(1);
  });

  test("other errors are not retried", async () => {
    for (const status of [403, 404, 409, 500, 503]) {
      const s = session();
      const attempt = vi.fn(async () => ({ response: answer(status) }));
      await withToken(s, attempt);
      expect(attempt).toHaveBeenCalledTimes(1);
      expect(s.signedOut).not.toHaveBeenCalled();
    }
  });

  test("a token that can't be fetched is a plain message", async () => {
    const s = { token: async () => { throw new Error("auth/network-request-failed"); }, signedOut: vi.fn() };
    await expect(withToken(s, vi.fn())).rejects.toThrow("We couldn't check your sign-in");
  });
});

describe("api() in accounts mode", () => {
  test("sends the token and never X-Viewer-Id", async () => {
    const store = { getItem: () => "1" };
    vi.stubGlobal("localStorage", store);   // a Viewing-as id left over in the browser
    const fetchMock = vi.fn(async () => answer(200, { ok: true }));
    vi.stubGlobal("fetch", fetchMock);
    setSession(session());
    expect(getSession()).not.toBeNull();
    await api("/groups/1/outings", { method: "POST", body: { title: "x" } });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/groups/1/outings");
    expect(init.headers).toEqual({ "Content-Type": "application/json", Authorization: "Bearer t1" });
  });

  test("retries a 401 with a fresh token, then reports the error", async () => {
    const fetchMock = vi.fn(async () => answer(401, { error: "Sign in first." }));
    vi.stubGlobal("fetch", fetchMock);
    const s = session();
    setSession(s);
    await expect(api("/groups")).rejects.toMatchObject({ message: "Sign in first.", status: 401 });
    expect(fetchMock.mock.calls.map(([, init]) => init.headers.Authorization))
      .toEqual(["Bearer t1", "Bearer t2"]);
    expect(s.signedOut).toHaveBeenCalledTimes(1);
  });

  test("an error carries its status and body (Finish signing up reads suggested_name)", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => answer(404, { error: "Finish signing up", suggested_name: "Sam" })));
    setSession(session());
    await expect(api("/me")).rejects.toMatchObject({ status: 404, data: { suggested_name: "Sam" } });
  });

  test("Viewing-as mode is unchanged: X-Viewer-Id, no Authorization", async () => {
    vi.stubGlobal("localStorage", { getItem: () => "7" });
    const fetchMock = vi.fn(async () => answer(200, {}));
    vi.stubGlobal("fetch", fetchMock);
    await api("/groups");
    expect(fetchMock.mock.calls[0][1].headers).toEqual({ "X-Viewer-Id": "7" });
  });
});

describe("words", () => {
  test("Firebase errors in plain words", () => {
    expect(signInErrorText("auth/popup-closed-by-user")).toBeNull();
    expect(signInErrorText("auth/invalid-credential")).toMatch("don't match");
    expect(signInErrorText("auth/email-already-in-use")).toMatch("Sign in instead");
    expect(signInErrorText("auth/weak-password")).toMatch("6 characters");
    expect(signInErrorText("auth/something-new")).toBe("Signing in didn't work. Try again.");
    expect(signInErrorText(undefined)).toBe("Signing in didn't work. Try again.");
  });

  test("the join page is recognized", () => {
    expect(joiningFrom("/join/abc_DEF-123")).toBe(true);
    expect(joiningFrom("/join/abc/")).toBe(true);
    expect(joiningFrom("/join/")).toBe(false);
    expect(joiningFrom("/groups/1")).toBe(false);
  });

  test("invite link, expiry and size", () => {
    expect(inviteLink("/join/tok", "http://127.0.0.1:8000")).toBe("http://127.0.0.1:8000/join/tok");
    expect(expiryWords("2026-12-26T21:00:00+00:00", { locale: "en-US", timeZone: "UTC" }))
      .toBe("Sat, Dec 26");
    expect(peopleWords(1)).toBe("1 person");
    expect(peopleWords(3)).toBe("3 people");
  });
});
