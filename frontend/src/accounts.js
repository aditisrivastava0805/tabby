// Accounts mode (X2 part 2): the parts of signing in that don't need Firebase
// itself, so they are in the main bundle and tested with vitest. The Firebase
// SDK lives in firebase.js, loaded only when /api/config says "accounts".
//
// A session is { token(forceRefresh) -> Promise<string | null>, signedOut() }.
// While one is set, api.js sends `Authorization: Bearer <ID token>` and no
// X-Viewer-Id. With none set (Viewing-as mode), api.js is exactly as before.

let current = null;

export function setSession(session) {
  current = session;
}

export function getSession() {
  return current;
}

/** Headers for a request in accounts mode: the ID token, never X-Viewer-Id. */
export function authHeaders(hasBody, token) {
  const headers = {};
  if (hasBody) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

export const TOKEN_TROUBLE =
  "We couldn't check your sign-in. Check your connection, then try again.";

async function tokenFrom(session, force) {
  try {
    return await session.token(force);
  } catch {
    throw new Error(TOKEN_TROUBLE);
  }
}

/** attempt(token) -> Promise<{ response, data }>. Sends with the current ID
 *  token; on a 401, gets a fresh one (getIdToken(true)) and tries once more;
 *  a second 401 means the sign-in is gone, so signedOut() sends the person to
 *  Sign in. Any other answer is returned as is. */
export async function withToken(session, attempt) {
  const first = await attempt(await tokenFrom(session, false));
  if (first.response.status !== 401) return first;
  const second = await attempt(await tokenFrom(session, true));
  if (second.response.status === 401) session.signedOut();
  return second;
}

/** A Firebase Auth error code in words; null when there's nothing to say
 *  (the person closed the Google window themselves). */
export function signInErrorText(code) {
  switch (code) {
    case "auth/popup-closed-by-user":
    case "auth/cancelled-popup-request":
    case "auth/user-cancelled":
      return null;
    case "auth/invalid-email":
      return "That email doesn't look right. Check it?";
    case "auth/missing-email":
      return "Type your email.";
    case "auth/missing-password":
      return "Type your password.";
    case "auth/invalid-credential":
    case "auth/invalid-login-credentials":
    case "auth/wrong-password":
    case "auth/user-not-found":
      return "That email and password don't match. Try again, or create an account.";
    case "auth/email-already-in-use":
      return "There's already an account with that email. Sign in instead.";
    case "auth/weak-password":
      return "Use at least 6 characters for your password.";
    case "auth/popup-blocked":
      return "Your browser blocked the sign-in window. Allow pop-ups for this site, then try again.";
    case "auth/account-exists-with-different-credential":
      return "That email already signs in another way. Use email and password instead.";
    case "auth/network-request-failed":
      return "We couldn't reach the sign-in service. Check your connection, then try again.";
    case "auth/too-many-requests":
      return "Too many tries. Wait a minute, then try again.";
    case "auth/operation-not-allowed":
      return "This way of signing in isn't turned on for this app.";
    default:
      return "Signing in didn't work. Try again.";
  }
}

/** The page a signed-out person is on decides what Sign in says. */
export function joiningFrom(pathname) {
  return /^\/join\/[^/]+\/?$/.test(pathname);
}

/** An invite's full link, from the API's path ("/join/<token>"). */
export function inviteLink(path, origin = globalThis.location?.origin ?? "") {
  return new URL(path, origin).href;
}

/** "Sat, Dec 26": when an invite stops working, in the reader's own time. */
export function expiryWords(iso, { locale, timeZone } = {}) {
  return new Date(iso).toLocaleDateString(locale, {
    weekday: "short", month: "short", day: "numeric", timeZone });
}

/** "4 people" / "1 person". */
export function peopleWords(count) {
  return `${count} ${count === 1 ? "person" : "people"}`;
}
