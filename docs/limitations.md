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
- "Viewing as" is not authentication: anyone can pick any name. The membership check
  on writes (decision 104) trusts the `X-Viewer-Id` header, so it stops honest mistakes,
  not someone who sends a member's id on purpose.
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
