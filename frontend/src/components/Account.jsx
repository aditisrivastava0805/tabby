// Accounts mode (X2 part 2): Sign in, Finish signing up and Sign out, in place
// of "Who are you?" and Viewing as. The server checks every request's
// Firebase ID token (X2 part 1); this only gets the token and shows the screens.
//
// Until someone is signed in and signed up, the page they opened shows Sign in
// (or Finish signing up) at its own URL, so an invite link comes back to the
// join page afterwards with no redirect to remember.

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api, useApi } from "../api.js";
import { joiningFrom, setSession, signInErrorText } from "../accounts.js";
import { clearDraft } from "../draftStore.js";
import Avatar from "./Avatar.jsx";
import Button from "./Button.jsx";
import Card from "./Card.jsx";
import Field, { TextInput } from "./Field.jsx";
import { ErrorMessage, Loading } from "./States.jsx";
import { ViewerContext } from "./Viewer.jsx";

const AccountContext = createContext(null);

export const EXPIRED_NOTICE = "Your sign-in expired. Sign in again to carry on.";
const LOAD_TROUBLE = "We couldn't load sign-in. Check your connection, then try again.";

/** Loads Firebase (its own chunk), follows who is signed in, and asks the API
 *  who that is (GET /api/me). `shell` lays out the page around what it gets. */
export function AccountsProvider({ config, shell }) {
  const navigate = useNavigate();
  const [auth, setAuth] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [user, setUser] = useState(undefined);   // undefined: Firebase is still restoring it
  const [notice, setNotice] = useState(null);
  const [me, setMe] = useState({ state: "idle" });
  const [meAttempt, setMeAttempt] = useState(0);

  useEffect(() => {
    let live = true;
    let stop = () => {};
    import("../firebase.js").then(({ startAuth }) => {
      if (!live) return;
      const started = startAuth(config);
      setSession({
        token: started.token,
        signedOut: () => { setNotice(EXPIRED_NOTICE); started.signOut(); },
      });
      stop = started.onChange((u) => setUser(u ?? null));
      setAuth(started);
    }).catch(() => live && setLoadError(LOAD_TROUBLE));
    return () => { live = false; stop(); setSession(null); };
  }, [config]);

  const uid = user?.uid ?? null;
  useEffect(() => {
    if (uid === null) { setMe({ state: "idle" }); return undefined; }
    let live = true;
    setMe({ state: "loading" });
    api("/me").then((person) => live && setMe({ state: "ready", person })).catch((e) => {
      if (!live) return;
      if (e.status === 404 && e.data && "suggested_name" in e.data) {
        setMe({ state: "needs-name", suggested: e.data.suggested_name ?? "" });
      } else {
        setMe({ state: "error", error: e.message });
      }
    });
    return () => { live = false; };
  }, [uid, meAttempt]);

  const signOut = useCallback(async () => {
    clearDraft();   // a half-typed outing belongs to whoever typed it
    setNotice(null);
    await auth?.signOut();
    navigate("/");
  }, [auth, navigate]);

  const ready = me.state === "ready";
  const people = useApi(ready ? "/people" : null);
  const viewer = ready ? me.person : null;
  const viewerValue = useMemo(() => ({
    people, viewer, viewerId: viewer?.id ?? null, choose: () => {}, accounts: true,
  }), [people, viewer]);
  const account = { signedIn: Boolean(user), person: viewer, signOut };

  let content = null;
  if (loadError) {
    content = <ErrorMessage message={loadError} onRetry={() => window.location.reload()} />;
  } else if (!auth || user === undefined) {
    content = <Loading label="Checking your sign-in…" />;
  } else if (user === null) {
    content = <SignIn auth={auth} notice={notice} onStart={() => setNotice(null)} />;
  } else if (me.state === "error") {
    content = <ErrorMessage message={me.error} onRetry={() => setMeAttempt((n) => n + 1)} />;
  } else if (me.state === "needs-name") {
    content = <FinishSignUp suggested={me.suggested} signOut={signOut}
                            onDone={(person) => setMe({ state: "ready", person })} />;
  } else if (!ready) {
    content = <Loading label="Checking your sign-in…" />;
  }

  return (
    <AccountContext.Provider value={account}>
      <ViewerContext.Provider value={viewerValue}>
        {shell(content)}
      </ViewerContext.Provider>
    </AccountContext.Provider>
  );
}

/** Top bar, where Viewing as is in Viewing-as mode: who you are, and Sign out. */
export function AccountMenu() {
  const account = useContext(AccountContext);
  if (!account?.signedIn) return null;
  return (
    <div className="viewer account-menu">
      {account.person && (
        <span className="account-who">
          <Avatar name={account.person.name} />
          <span className="viewer-name account-name">{account.person.name}</span>
        </span>
      )}
      <Button variant="text" onClick={account.signOut}>Sign out</Button>
    </div>
  );
}

/** Sign in: Google, or email and password (both also work against the Auth
 *  emulator). The same card creates an account. */
export function SignIn({ auth, notice, onStart }) {
  const location = useLocation();
  const joining = joiningFrom(location.pathname);
  const [creating, setCreating] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(null);   // "google" | "email"
  const [error, setError] = useState(null);

  const run = async (which, action) => {
    onStart();
    setBusy(which);
    setError(null);
    try {
      await action();   // on success Firebase reports the user and this screen goes away
    } catch (e) {
      setError(signInErrorText(e?.code));
      setBusy(null);
    }
  };
  const submit = (e) => {
    e.preventDefault();
    run("email", () => (creating ? auth.createAccount : auth.signIn)(email.trim(), password));
  };

  return (
    <div className="stack sign-in">
      <h1 className="display">Hi there 👋</h1>
      {notice && <p className="notice" role="status">{notice}</p>}
      <Card>
        <h2 className="heading">{creating ? "Create your account" : "Sign in"}</h2>
        <p className="muted">
          {joining ? "Sign in to join the group you were invited to."
            : "Sign in to see your groups and who owes what."}
        </p>
        <Button variant="secondary" disabled={busy !== null}
                onClick={() => run("google", auth.google)}>
          {busy === "google" ? "Opening Google…" : "Continue with Google"}
        </Button>
        <p className="muted small or-line">or with email</p>
        <form className="stack-tight" onSubmit={submit} noValidate>
          <Field label="Email">
            {(props) => (
              <input className="input" type="email" autoComplete="email" inputMode="email"
                     value={email} onChange={(e) => setEmail(e.target.value)} {...props} />
            )}
          </Field>
          <Field label="Password" helper={creating ? "At least 6 characters." : undefined}>
            {(props) => (
              <input className="input" type="password"
                     autoComplete={creating ? "new-password" : "current-password"}
                     value={password} onChange={(e) => setPassword(e.target.value)} {...props} />
            )}
          </Field>
          {error && <p className="field-error" role="alert">{error}</p>}
          <Button type="submit" disabled={busy !== null}>
            {busy === "email" ? (creating ? "Creating your account…" : "Signing in…")
              : (creating ? "Create account" : "Sign in")}
          </Button>
        </form>
        <Button variant="text" disabled={busy !== null}
                onClick={() => { setCreating((c) => !c); setError(null); }}>
          {creating ? "Already have an account? Sign in" : "New here? Create an account"}
        </Button>
      </Card>
    </div>
  );
}

/** Finish signing up: the name friends see (POST /api/me), once. */
export function FinishSignUp({ suggested, signOut, onDone }) {
  const location = useLocation();
  const [name, setName] = useState(suggested ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const submit = async (e) => {
    e.preventDefault();
    if (name.trim() === "") return setError("Type the name your friends know you by.");
    setBusy(true);
    setError(null);
    try {
      onDone(await api("/me", { method: "POST", body: { name: name.trim() } }));
    } catch (err) {
      setError(err.message);   // 409: "Someone already uses the name Sam. Try adding an initial."
      setBusy(false);
    }
    return undefined;
  };

  return (
    <div className="stack sign-in">
      <h1 className="display">Welcome to Tabby 👋</h1>
      <Card>
        <h2 className="heading">What should friends call you?</h2>
        <p className="muted">
          This is the name your friends see in groups and splits. You can't change it later.
          {joiningFrom(location.pathname) && " Then you can join the group."}
        </p>
        <form className="stack-tight" onSubmit={submit} noValidate>
          <TextInput label="Your name" value={name} onChange={setName} placeholder="Sam"
                     error={error} autoFocus />
          <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Continue"}</Button>
        </form>
        <Button variant="text" onClick={signOut} disabled={busy}>Use a different account</Button>
      </Card>
    </div>
  );
}
