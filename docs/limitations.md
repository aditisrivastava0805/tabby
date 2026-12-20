# Known limitations

What Tabby doesn't handle, by design or for now. Documented here rather than fixed; CLAUDE.md links here.

- Receipt scanning: on a receipt with neither a subtotal line nor quantity lines, the
  summary region can't be found, so a misread "Tip"/"Tax"/"Total" (decision 122) isn't
  recognized. `item_after_summary` catches it only below an exact Tax, Tip or Total
  line; otherwise only the total check can.
- Receipt scanning needs macOS (Apple Vision); elsewhere the button is hidden.

- Process crashes only. Relies on SQLite commit durability; no handling of power loss,
  disk corruption, or a deleted database file.
- One runner per database. Two runners resuming the same run is undefined.
- Tokens are kept forever. Real services expire them, which reopens the duplicate window.
- Only works against services that honor idempotency tokens.
- Names are identities. Two different people with the same name are one person.
- At most 10 people per event or group settle-up, because exact-minimum settlement is
  exponential.
- A shared item is split equally; weighted shares are not planned.
- In Viewing-as mode (the default, and every demo mode), "Viewing as" is not
  authentication: anyone can pick any name. The membership check on writes (decision
  104) trusts the `X-Viewer-Id` header, so it stops honest mistakes, not someone who
  sends a member's id on purpose. Accounts mode (X2, `FIREBASE_PROJECT_ID`) checks a
  Firebase ID token instead.
- Accounts mode has run end to end only against the Firebase Auth emulator (CI's
  `e2e-accounts` job). A real Firebase project, and deploying with accounts, are the
  owner's steps (they need a Google account); until then real Google sign-in is untested.
- Accounts mode offers Google and email/password only: no password reset, no email
  verification, no account deletion, and an email account can't be linked to a Google
  one with the same address.
- Accounts mode doesn't check token revocation: a revoked or signed-out token keeps
  working until it expires (Firebase ID tokens last at most an hour).
- Accounts mode with `FIREBASE_AUTH_EMULATOR_HOST` set accepts unsigned emulator tokens
  for any uid. It is for local runs: the app refuses to start that way unless it listens
  on a loopback address (decision 174), but anything else on the same machine can still
  sign in as anyone.
- Names are unique across the whole app (they are identities in a split), so signing
  up with a name someone else has is refused (409) and says that the name is in use.
- Invite links can't be revoked before their 7 days are up; anyone holding one can join.
- Accounts mode has no inbox page (the mock inbox shows every group's requests).
- Insights spend adds up each outing's own shares, while the hub rounds once across
  the open outings (decision 50), so the two can differ by a cent for a person.
- The live demo (P4, `live_demo.py`) is one container with its data inside it: anyone
  who opens it shares one set of groups until the nightly reset (10:00 UTC by
  default), and a host that restarts the container resets it too. Nothing guards
  against a visitor deleting or editing what others made, beyond the 256 KB request
  limit and the 10-person cap. No rate limiting, no accounts (X2).
- If the app process is hard-killed while a runner is sending, the runner child keeps
  going for a moment. After restarting the app, wait a few seconds before Resume (two
  runners on one run database is the "one runner per database" limit above).
  The Docker image avoids this in both modes: `serve.py` (and `live_demo.py` behind
  it) runs the app in its own process group and never starts a new app until the old
  group (app, service, every runner) is gone, so product mode's auto-resume at start
  can't race an orphan runner. Running `python app.py` by hand has no such guard.
- Product mode (P5, decisions 177-185) has receipt scanning off: the default Apple
  Vision backend is macOS-only, the container is Linux, and a paid API needs the
  owner's account (decision 113).
- Product backups are written to the same volume as the data (`data/backups`), so they
  don't survive losing the volume. Copying them off the host is the host's job.
- The product container restarts its app once a night for the cold backup (decision
  182): about 10 seconds when requests fail and the page needs a refresh. A settle-up
  that was sending is finished by auto-resume on the restart.
- Restoring a backup is a manual step (stop, copy files over `data/`, start); see
  docs/operations.md. There is no restore button.
- Tabby isn't hosted (decision 186). Viewing-as modes can be opened from phones on the
  same Wi-Fi (`--host 0.0.0.0`), but no one can open it over the internet.
- Product mode locally runs against the Auth emulator, which works only on 127.0.0.1
  (decision 174): one computer. Several friends means several browser profiles or
  private windows on it, and invite links point to 127.0.0.1. "Continue with Google"
  shows the emulator's stand-in window; real Google sign-in needs a real Firebase project.
- The nightly backup (product) and nightly reset (showcase) happen at 10:00 UTC only if
  the app is running then. Auto-resume runs at every start.
