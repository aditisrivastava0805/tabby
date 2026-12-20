# Engineering log

A dated entry for each milestone: what was built, the owner's decisions and overrides,
any bug and how its cause was found, and the commit. Numbered decisions are in
[CLAUDE.md](../CLAUDE.md); what's next is in [process/roadmap.md](process/roadmap.md).

The project began as a class project; the graded version is tag `final-submission`
(7ef01fc). Entries are kept as written, apart from course wording removed in P1. Older
entries name files by their path at the time (`NOTES.md` is this file;
`docs/STRETCH.md` is now `docs/process/roadmap.md`).

## 2026-11-12: Milestone 1, mock service with durable idempotency (`bd7a500`)

**Built:** `POST /charge` service with an `Idempotency-Key` header. The charge and its
key row are saved in one transaction, committed before the response is sent. A repeated
key replays the saved response; a repeated key with a different body gets 422. Tests run
the service as a subprocess, including a kill and restart.

**Agent catch at planning time (not a bug):** CLAUDE.md's invariant originally said the
service commits the effect and the token in one transaction "with a UNIQUE constraint on
the token", which implied a single `charges` table with a unique token column. The agent
caught in the Milestone 1 plan, before any code, that this breaks the negative control:
with dedup off, the same token must produce 2 effects, and a UNIQUE token on the effects
table would make the second insert impossible. Fix: two tables. `charges` has a
non-unique token column; `idempotency_keys` holds the uniqueness (token is the primary
key) and the saved response.

**My decisions / overrides:**
- Dropped the key-order test as trivial (the body had a single field).
- Switched test kills to `proc.kill()` so the tests also run on Windows.
- Added the `REPLAY key=...` log line so replays are visible.

## 2026-11-23: Pivot to the group bill splitter (tag `pivot-bill-split`, plan `7a18b5d`)

**Why:** feedback on the original scope (a generic crash-resilient task
runner) asked for a more creative, real-world use case.

**What changed:** docs only. The tag marks the last pre-pivot commit. CLAUDE.md now
describes a bill splitter on top of the payment requester: new terms (payer owes, payee
is paid back), split-engine invariants (integer cents, exact shares, zero balances,
deterministic output), decisions 13-18, new out-of-scope items, and the revised
milestone list.

## 2026-11-23: Milestone 2, service pivot to payment requests (`2097e05`)

**Built:** `/charge` renamed to `POST /payment-requests` with body
`{payer, payee, amount_cents}`. The `charges` table became `payment_requests`; the
response carries `request_id` and echoes the request. Idempotency behavior is unchanged.
Tests renamed; 24 pass.

**My decisions:**
- Reject `payer == payee` with 400, without consuming the key (added to the
  invalid-body cases).
- Echo payer, payee, and amount_cents in the response.
- Restored the key-order test: with three fields, an honest retry could send keys in a
  different order and must not get a 422.

**Approved deviations from the agent's plan:**
- Extra test `test_response_echoes_the_request`, so the echo decision is tested.
- `test_unknown_path_is_404` renamed to `test_old_charge_path_is_404`, since it now
  posts to `/charge`.

Also added: a payer/payee swap case for the 422 test, so sorting keys can't conflate
"Bob owes Alice" with "Alice owes Bob".

**Bugs:** none.

## 2026-11-25: Milestone 3, runner happy path (`8000ebe`)

**Built:** `runner.py`. On the first start it copies the whole payments list into its
own SQLite file as `PENDING` steps (one file = one run). For each step in order: set
`IN_PROGRESS` and save a random UUID token in one transaction, send the request with
that token, check the response, then save it and set `COMPLETED`. On restart, an
`IN_PROGRESS` step is retried with its stored token, and the payload always comes from
the run DB, never the file. If the payments file no longer matches the stored list,
the runner refuses before sending anything. 28 new runner tests (52 total), all run the
runner as a subprocess; a small in-test stub server covers 5xx, 4xx, timeout, and
wrong-echo answers that the real service never gives.

**My decisions (approved from the plan, recorded as decisions 19-23):**
- Payments file is a plain JSON list of `{payer, payee, amount_cents}`.
- Exit codes: 2 invalid file/args, 5 payments file changed (nothing sent).
- Empty payments list rejected for now; revisit in Milestone 5.
- `--timeout` argument, default 5 seconds, so the timeout test runs in under a second.
- M3's "event loader" became a "payments loader"; the event loader moves to M5.

**My addition (decision 24):** verify a 200 before marking `COMPLETED`. The response
must have `request_id` and echo payer, payee, and amount_cents exactly; otherwise print
both, leave the step `IN_PROGRESS`, and exit 6.

**Agent catch while implementing my addition:** in Python `1250.0 == 1250` and
`True == 1`, so a plain dict comparison would accept a float or bool echo. The check
compares canonical JSON text instead, and the test includes a float-amount echo.

**Bugs:** none in the code. The first manual smoke run failed with "no such file or
directory" because of a zsh quoting quirk in the shell script (a command stored in a
variable isn't split into words); rerun with a shell function, it worked.

## 2026-11-26: Milestone 4, crash injection, recovery, and negative control (`ec78c00`)

**Built:** crash injection in `runner.py`. `CRASH_AT` names one of four points, one
per crash window: `before_intent` (A), `after_intent` (B), `after_effect` (C),
`after_complete` (D). `CRASH_ON_STEP=K` picks the step (default 1). The runner dies
with `os._exit(7)`, so no `finally` blocks or cleanup run, just like a real kill. The
service gained `--no-dedup`, which skips the `idempotency_keys` table entirely.
14 new tests (66 total), all with the runner and service as real subprocesses.

**The main demo (window C) works:** with a crash after the service recorded step 2,
step 2 is `IN_PROGRESS` and the service has 2 requests. On resume the runner retries
with the same token, the service logs `REPLAY` for that key and returns the saved
response (`request_id` 2), and the total stays at 3. **Negative control:** the same
scenario against `--no-dedup` gives 4 requests, two with step 2's token. The runner
behaves identically in both, so "no duplicate" comes from runner + service together.

**My decisions (approved from the plan, recorded as decisions 25-32):**
- Crash point names, exit code 7, `CRASH_ON_STEP` 1-based with default 1.
- Unknown `CRASH_AT` or bad `CRASH_ON_STEP` is exit 2, so a typo can't disable a crash.
- The window C crash sits right after `send()` returns, before the response check.
- stdout is flushed before `os._exit`, otherwise earlier output is lost.
- Negative control moved from M6 into M4 (decision 4 updated; M6 is now inbox only).
- `--no-dedup` skips the keys table; side effect: no 422 for a reused key.

**My changes to the plan:**
- Startup line `crash injection armed: CRASH_AT=... on payment K` when a crash is set,
  so a leftover env var is obvious in a demo, with a test (decision 33).
- `CRASH_ON_STEP` without `CRASH_AT` is rejected with exit 2 (decision 34). The agent
  had first added this unasked, removed it as unapproved, and flagged it; I approved it.

**Bugs:** none.

## 2026-11-27: Milestone 5, split engine (`ad33662`)

**Built:** `split.py`, a pure function from an event file to payments. Each person's
share is computed exactly with fractions, summed across the whole event, and rounded
once to cents (largest remainder, ties alphabetical), so shares always add up to the
event total. Settlement finds the exact minimum number of payments: split the people
into as many zero-sum groups as possible, since a group of m people settles in m - 1
payments. The search is over subsets, which is why events are capped at 10 people.
Greedy (largest debtor pays largest creditor) is kept only as a test baseline. The
runner now takes `--event` and calls the engine, so the demo is one command; the window
C test and the `--no-dedup` negative control now run on engine-computed payments.
104 tests (40 new in `test_split.py`, plus runner tests for a cosmetic event change
resuming normally and a zero-payment event creating no run).

**Results:** all four of my hand-worked fixtures match exactly, shares and payments.
On `greedy_loses.json` greedy uses 4 payments and the engine 3. 300 seeded random
events settle to zero and match an independent brute-force minimum.

**My decisions (recorded in CLAUDE.md):**
- Fixture format: tax and tip in cents as printed; discounts as negative-price items;
  itemized or split-evenly receipts; tax and tip proportional to each person's
  post-discount subtotal; rounding once across the event (decisions 14-17 revised).
- Among several minimum settlements, a fixed search order over sorted names picks one;
  payments are output sorted by (payer, payee) (35).
- An event needing zero payments: `nothing to send`, exit 0, no run created (36).
- `--event` replaces `--payments`; the payments loader is removed (37).
- A person whose discount makes their subtotal negative is rejected (38).
- Receipt `id` is required and unique (39).
- Confirmed that I paid every receipt in `outings_even_split.json`.

**My changes to the agent's work:** the agent rejected unknown keys everywhere,
including at the top level of the event file. I asked for an optional top-level
`"description"` string (and nothing else new), with a test. Zero-cent items allowed.

**Bugs:** one, in a test, not the engine. The "11 people" validation case listed P0-P10
as sharers but left the receipt's payer as Alex, so the event had 12 people and the
error message didn't match. Fixed by making P0 the payer.

## 2026-11-30: End-to-end demo script, ahead of Milestone 6 (`2df2e5e`)

**Built:** `demo.sh` and `DEMO.md`. From a clean state the script runs the sushi
dinner fixture through two rounds, pausing before each step. In each round it starts
the service on a free port with a fresh database, runs the runner with
`CRASH_AT=after_effect CRASH_ON_STEP=3` (window C on Drew -> Alex $9.22), shows the
runner's steps table and the service's count, resumes, and lists every request the
service recorded. Round 1 (dedup on): 3 then 6, with one `REPLAY` line for Drew's
token. Round 2 (`--no-dedup`): 3 then 7, Drew asked twice under the same key. The
script checks every exit code and count and stops with `DEMO FAILED` if one is wrong.
It stops the services and deletes its temp folder on exit, including Ctrl-C.

**My decisions:**
- Build the demo before the inbox (Milestone 6), as an exception to the milestone
  order. Requests are listed by reading the service's SQLite file (decision 6) until
  the inbox exists.
- Show the runner's steps table after the crash, so the `IN_PROGRESS` step is visible.
- Delete the work folder by default; `--keep` keeps it and prints the path.

**Notes:** the fixture wraps the event in `input`/`expected`, and the runner rejects
unknown keys, so the script copies `input` to a temp `event.json`.

**Bugs:** none in the code. An early Ctrl-C check seemed to show the service left
running, but that test had started the script with `&`, and a non-interactive shell
starts background jobs with SIGINT ignored, so the trap never fired. Run in the
foreground, as in a terminal, Ctrl-C exits 130 and cleans up.

## 2026-12-01: Milestone 6, read-only inbox page (`e79e7e6`)

**Built:** `GET /inbox` on the mock service. One section per payee, sorted by name,
listing the requests they received: request_id, payer, amount in dollars, and the
first 8 characters of the idempotency key. A payer -> payee pair that appears more
than once is marked DUPLICATE (same rule as `demo.sh`). The top line says
`Dedup: ON` or `Dedup: OFF` and gives the request count. Plain HTML with a 2-second
`meta refresh`, no JavaScript, no forms or buttons, names HTML-escaped. Only the
exact path `/inbox` is served; every other GET is 404. `demo.sh` prints the inbox URL
at the start of each round. 17 new tests in `tests/test_inbox.py`; 121 pass.

**My decisions:**
- Switch the service to a threaded server (decision 44) rather than a short socket
  timeout. The runner stays strictly sequential, so the "no concurrency" rule still
  holds for it; recorded in CLAUDE.md.
- Every request opens its own SQLite connection, with an explicit 5 s busy timeout.
- `demo.sh` uses a fixed port, 8765, for both rounds (`--port` / `DEMO_PORT`,
  free-port fallback), so one browser tab works for the whole demo, plus a reload
  reminder before round 2 (decision 45).
- Accepted the recommendations for sections (payees with requests only), order,
  duplicate rule, and exact path match (decisions 40-43).

**Bugs:**
- Found in planning, not shipped: the old single-threaded service would block the
  runner's POST behind a browser's idle connection until the 5 s timeout (exit 3).
  Confirmed by running the new idle-connection test against the old server: it
  failed with a timeout. It passes on the threaded server.
- In a test: the first dedup-status test used both the `service` and
  `no_dedup_service` fixtures, which share `tmp_path` and so the same DB file. Split
  into two tests.

**Manual check:** no browser was available to the agent, so a script polled
`/inbox` every 0.3 s while holding an idle connection open, during a full
`demo.sh` run. Round 1 ended with 6 rows, no duplicates, Dedup ON; round 2 with 7,
Drew -> Alex #3 and #4 marked DUPLICATE, Dedup OFF. No runner timeouts.

## 2026-12-02: W1a, Flask API, app.db, seed data, API tests (`6733b5f`)

**Built:** the first half of milestone W1, the app's backend. `app.py` is a Flask JSON
API: people, groups, inviting members, sample receipts read from the hand-checked
fixtures, and outings with itemized or even-split receipts (preview without saving,
save, detail). `store.py` holds the `data/app.db` schema, seed data (12 people covering
every fixture name; Sushi crew, Weekend trip and Pizza night; no outings) and the
mapping from a saved outing to `split.py`'s event format. The app never splits, rounds
or settles: every share, balance and payment comes from `split.py`, and shares are
recomputed on each read rather than stored. `split.py`, `runner.py` and `service.py`
are unchanged. 59 new tests; 180 pass.

**Results:** all four fixtures entered through the API give exactly their expected
shares and payments. Sushi with its printed total of 13166 ($131.66) matches. Smoke test
on the real server: 5 simultaneous Saves with one key gave one 201, four 200s and one
outing.

**My decisions:**
- Confirmed decisions 47 (app storage) and 53 (receipt-total check warns, doesn't
  block).
- Approved D1-D10 as decisions 56-65: `data/` folder, port 8000, seed on first start
  plus `--reset`, a `client_key` on Save outing, dollar parsing in JS tested with
  vitest (API takes integer cents only), breakdown without per-item cents, one receipt
  per pass in the flow, title plus optional date, samples read from `tests/fixtures`,
  "Save outing" instead of Approve.
- Per-outing payments are never shown as what will be sent, since settle-up nets
  across outings (decision 49). The API names them `payments_if_settled_alone`.
- Corrected the sushi printed total in the plan: 13166, not 16166.
- The same `client_key` with a different body is rejected with 422 and changes
  nothing, matching decision 3. Bodies are compared as canonical JSON, including the
  group, so reordered keys still count as a repeat.
- Kept `paid_cents` and `total_cents`; reworded the app invariant: no splitting,
  rounding or settlement outside `split.py`; adding up whole-cent amounts it already
  produced is allowed.

**Design notes:** tables are SQLite `STRICT`, so a float or string can't be stored as
cents even if the app let one through. An outing and all its receipts are written in
one transaction. The `client_key` check and insert run under `BEGIN IMMEDIATE`, so two
copies of one Save can't both see "no outing yet".

**Bugs:** none in the code. In a test, the first "negative person subtotal" case used a
-1800 discount, which still left Casey's subtotal positive; changed to -5000 before the
first run. A mutation check (dropping the tip from the event mapping) failed 9 tests,
confirming the fixture tests catch a wrong mapping.

## 2026-12-02: W1b, React frontend for the add-outing flow (`fccd3a6`)

**Built:** the second half of W1. A React + Vite app in `frontend/` (plain CSS using
only `tokens.css`, Plus Jakarta Sans bundled, no CDN). It has a temporary start page
listing each group's outings, the five-step add-outing flow (group, receipt, results,
who had what, review + Save outing), and outing detail. Flask serves the built files
from `frontend/dist`, which is committed so the app runs without Node; any page path
falls back to `index.html` so a refresh works, and unknown `/api` paths stay JSON 404s.
New endpoint `POST /api/receipt-total` gives step 3 the receipt's total from
`split.receipt_total` before anyone is tapped. JavaScript never adds, splits or rounds
money: it parses typed dollars to cents with string operations, formats cents, and shows
what the API returned. 19 new pytest cases (199 total) and 71 vitest cases.

**Results:** a headless-Chrome walk-through of the sushi fixture (import, printed-total
mismatch then match, untap and retap an item, review, Save) shows exactly the fixture's
shares on review: Alex $8.78, Blair $28.53, Casey $31.16, Drew $9.22, Emery, Finley and
Gray $17.99. No page errors, no horizontal scroll at 375px or 1280px.

**My decisions (66-75):**
- B1-B6 approved as recommended: a receipt-total endpoint rather than faking sharers or
  adding in JavaScript; live totals only once every item has someone; "Step N of 5";
  per-outing payments hidden in W1; balances worded with names until "Viewing as";
  the draft is lost on refresh for now, with `sessionStorage` planned for W4.
- My addition: `crypto.randomUUID()` exists only in secure contexts, so opening the app
  from a phone over `http://<LAN IP>` would break Save. Fallback builds a version 4 UUID
  from `crypto.getRandomValues`, with a vitest.
- My addition: a "Next: settle up with the group" card on outing detail, disabled and
  marked "Coming soon", so the flow doesn't dead-end.
- My addition after clicking through: "Everyone" and "Clear" under each item in step 4.
- Target width changed to laptop/desktop, since I demo on a laptop. Phones must stay
  usable; phone polish moved to S8. CLAUDE.md rule 9 and W1's "done when" updated.

**Agent changes to the plan (approved at review):** importing a sample keeps the title
typed in step 1 (the sample's title is its file name); the `client_key` is renewed
whenever the outing's content changes rather than on every visit to review, so an edited
draft is never refused with a 422 while a double-click still reuses the key.

**Bug: an unfinished receipt crashed the review screen.**
- *Symptom:* after "Add another receipt" on review, pressing Back on the new, empty
  receipt returns to review. `toApiOuting` throws on the empty receipt ("Who paid this
  bill?") during render, and React unmounts the whole app on an uncaught render error,
  leaving a blank page. Step 4's running totals had the same exposure.
- *How the cause was found:* not seen in the browser. The agent found it while writing
  step 5, by tracing every way back into review: step 2's Back goes to review when
  there are several receipts, and it skips step 2's validation, so review can receive a
  receipt that was never checked. `toApiOuting` was written to throw on incomplete
  receipts, and nothing caught it.
- *Fix:* a non-throwing `tryApiOuting` reports the first unfinished receipt. Review shows
  a "Receipt N isn't finished" card with "Finish it" and "Remove it", and Save is
  disabled. Step 4's totals show the same message instead of calling the API.
- *Test:* `draft.test.js` "tryApiOuting names the first unfinished receipt instead of
  throwing": a finished receipt plus an empty one gives `unfinished: 1` and the error,
  and a finished-only draft gives the same body as `toApiOuting`.

**Other bugs:**
- Found in the first screenshot pass: validation messages stayed visible after the field
  was fixed ("Give the outing a name" under a typed name), because errors were only
  recomputed on Next. They now recompute on every change once Next has been tried.
- In the screenshot script, not the app: review first showed no Drew. To demonstrate an
  unassigned item the script untapped Drew, then re-tapped the first chip in the row,
  which is Alex. Fixed to re-tap Drew; the script now also compares the review's shares
  with the fixture.

## 2026-12-02: W2, Home, "Viewing as", group hub and running balances (`e6a5d72`)

**Built:** `GET /api/groups/<id>/balances` turns all of a group's unsettled outings into
one split.py event and returns each member's share, paid and balance, the fewest
payments, and how many payments settling each outing on its own would take.
`GET /api/people/<id>/groups` gives Home the viewer's groups and their net balance in
each. The frontend gained the "Viewing as" picker ("Who are you?" on a first visit,
remembered in `localStorage`, switchable from the top bar), a Home page replacing the
temporary start page, and the group hub: your balance, "If you settled up now" (with
Settle up disabled until W3), everyone's balance, and the outings. "Add an outing" on a
hub opens the flow with that group picked; outing detail links back to its hub. All
money still comes from split.py; JavaScript only formats it. 12 new pytest cases
(211 total), 19 new vitest cases (90 total).

**Results:** your `group_two_outings` fixture entered through the API gives exactly its
shares, balances and 6 payments, and 8 if each outing were settled alone. A
headless-Chrome walk-through: as Alex, "you're owed $110.88" and six "… pays you"
lines; as Casey, "you owe $7.16" and "You pay Alex"; Harper sees only Weekend trip; no
console errors and no horizontal scroll at 1280px or 375px.

**My decisions:**
- Confirmed decision 50: group balances come from one combined event, the same one W3's
  runner will get, so the preview is exactly what would be sent. Accepted the side
  effect: rounding happens once across the group, so a group share can be 1 cent off
  the sum of the outings' own shares (two $10 bills split 3 ways: 668 vs 667). The hub
  says so in one line.
- Group fixtures go in `tests/fixtures/groups/` (decision 76).
- "Viewing as": ask on first visit, Home lists only my groups (decision 77).
- Approved the "6 payments instead of 8" count (decision 78).

**Bug: the new fixture broke 5 existing tests.**
- *Symptom:* after committing `group_two_outings.json`, 5 tests failed with
  `KeyError: 'input'` (four in `test_split.py`, one for `/api/samples`).
- *How the cause was found:* the agent ran the suite before planning. Phase 1 tests and
  the samples endpoint read every `tests/fixtures/*.json` as a single event with an
  `input` key, and the group fixture has `outings` instead.
- *Fix:* moved the fixture to `tests/fixtures/groups/` (`9529ca1`), content unchanged.
  The glob doesn't look in subfolders, so no phase 1 test changed.

**Other bug:** found in the first 375px screenshot: in the hub's balance list the
"share · paid" figures didn't wrap, squeezing names to one letter per line. The figures
now sit under the name.

## 2026-12-02: W3a, settle-up backend, submission safety, locking, Resume (`86de331`)

**Built:** the backend half of W3. Approve (`POST /api/groups/<id>/settle-ups`) turns
the group's open outings into one split.py event, stores it in `app.db`, locks the
outings and starts `runner.py` on it as a subprocess with the settle-up's own run
database. `GET /api/settle-ups/<id>` reads that run database read-only for each
payment's status; `POST /api/settle-ups/<id>/resume` starts the runner again on the
same run database. `python app.py` now also starts the mock service (port 8001) and
stops it on exit; `--demo` enables the crash control. New `settleup.py` holds the
runner bookkeeping. The app still never sends a request itself: only runner.py does.
`split.py` and `runner.py` unchanged. 22 new tests (233 total).

**Results:** your two-outing fixture settled through the API puts exactly its 6
payments in the service database. On the real server with a demo crash on payment 3
(Drew -> Alex): two identical Approves gave 201 then 200; payment 3 showed
"unconfirmed"; Resume logged "retrying with stored token", the service logged one
`REPLAY`, and the inbox showed 6 requests, no duplicates. Through the app with dedup
off, the same steps give 7. Mutation checks: Resume starting a fresh run database,
dropping the key re-check under the write lock, passing crash variables without
`--demo`, and disabling the completion repair each made its test fail.

**My decisions:**
- Confirmed 51, 52, 54, 55 and approved D1-D10 as decisions 79-84: approve only the
  outings you saw (79), the app starts the service and refuses Approve with nothing
  created if it's down (80), outings leave the balances at Approve and are "settled"
  once sending completes (81), one unfinished settle-up per group (82), inbox links go
  to the service's own `/inbox` (83), zero-payment settle-ups allowed (84).
- My addition: completion must not rely on the waiter thread alone. Reading a
  settle-up marks it completed if no runner runs and its run database holds every
  payment COMPLETED (decision 85). The agent made it check the step count too, since a
  run that hasn't started also has no unfinished steps.
- My addition: Flask's reloader is never used, so two services can't start.
- Inbox duplicate mark changed to "same idempotency key" (`2b9b5e5`), see below.

**Design notes:** locking is enforced by SQLite triggers rather than a check in an
endpoint, because no edit endpoint exists yet (S4) and any future one inherits it.
"One unfinished settle-up per group" is a partial unique index, so two simultaneous
Approves can't both get through. The runner registry counts a settle-up as running
until its exit code is written, so the status never shows a gap where the runner has
exited but nothing is recorded. Resume rewrites the event file with an atomic
replace, so a runner reading it never sees half a file.

**Bug: a test helper sent a different body on the repeat.**
- *Symptom:* the double-submit test got 201 then 422 instead of 201 then 200.
- *How the cause was found:* 422 means "same key, different body". The helper read the
  open outings on every call; after the first Approve they were locked, so the repeat
  sent `outing_ids: []`. The app was right to refuse.
- *Fix:* the test resends the identical body, as a browser does.

**Found along the way:**
- The W2 commit had cut CLAUDE.md's last line mid-sentence; restored from history.
- Two W1 tests compare exact response shapes and were extended for the new outing
  fields `status` and `settle_up`; no checked value changed.
- Ctrl-C seemed not to stop the service in a smoke test. The cause was the test, not
  the app: a shell script's background jobs ignore SIGINT, so the app never got it.
  Started with SIGINT restored, Ctrl-C stops both.
- Every settle-up shares `data/service.db`, so the inbox's old pair rule would mark a
  later settle-up asking the same person again as `DUPLICATE`. You chose to change the
  display rule to "same idempotency key" in `service.py` and `demo.sh` (`2b9b5e5`).
  No existing inbox test needed changing (their duplicates already shared a key); one
  test added for the same pair under a new key. Full suite and `demo.sh` pass.

## 2026-12-02: W3b, Approve screen, settle-up status, Resume; W3 done (`d2270df`)

**Built:** the frontend half of W3, which completes the milestone. An Approve screen
(`/groups/:id/settle-up`) lists the requests that will be sent and the outings they
lock, with the "crash on payment K" chips in `--demo`. A status page
(`/settle-ups/:id`) polls once a second while sending and shows each request as
Pending, Sending, Not confirmed or Delivered, with Resume, "Open the inbox", a link
per delivered request, and the runner's log in demo mode. The hub shows an unfinished
settle-up as its own card, "All square" only when nothing is open or still sending,
"Being settled" / "Settled" badges and past settle-ups. Outing detail and Home follow
the same states (Home needed one API field, `unfinished_settle_up_id`). JavaScript
still does no money math. 7 new vitest cases (97 total), 1 new pytest assertion set
(234 total).

**Results:** a headless-Chrome walk-through on the real app with `--demo` and your
two-outing fixture: a same-tick double-click on Approve made one settle-up; the crash on
payment 3 showed Delivered, Delivered, Not confirmed, Pending x3; the hub didn't say
"All square" while stopped; Resume delivered all 6; the inbox showed 6 requests and no
DUPLICATE; hub, Home and outing detail then said settled. No horizontal scroll at
375px; the only console error was the deliberate visit to a missing settle-up.

**My decisions:**
- Approved W3b. A settled outing's breakdown still says "Blair owes $28.53"; reworded
  in W4.
- Added a monospace token for the run log, system fonts only (`--font-mono`), recorded
  in DESIGN.md and `tokens.css`. The agent first set it at 13px, outside the type
  scale, and moved it to the small size (14px) before committing.
- Duplicate mark now compares idempotency keys (`2b9b5e5`, see W3a).

**Bug: a double-click could send two Approves with different keys.**
- *Symptom:* two clicks on "Approve and send" in the same tick sent two POSTs with
  different `client_key`s. Reproduced afterwards with the old code rebuilt in a scratch
  folder: `[["d24f5904", 409], ["bc80a339", 201]]`. The server still made one
  settle-up, but only because of the one-unfinished-per-group rule (decision 82); the
  second request was refused with 409 "already in progress", which the page would show
  as an error. The key (decision 51) was meant to stop this on its own and didn't.
- *How the cause was found:* by reading the click handler while writing it, before any
  run. The key and the "already submitting" flag were React state. A click handler
  sees the state from the last render, and React re-renders between clicks, not
  inside one tick. So the second click still saw "no key yet, not submitting", made a
  fresh key, and sent again.
- *Fix:* the key and the in-flight flag live in refs (`useRef`), which change
  immediately, so the second click sees the first click's key and returns early. A
  retry after an error still reuses the key for the same body (`keyForBody`), and a
  changed body (reloaded outings, a different demo crash) gets a new one, so it is
  never refused with 422.
- *Check:* the same reproduction with the fixed build sends one POST (`201`). Vitest
  covers `keyForBody` (same body keeps its key, a different body gets a new one).

**Other bugs:**
- Found in the first screenshot pass: while a settle-up was stopped, the hub had two
  primary buttons ("Add an outing" and "Resume"); DESIGN.md allows one per screen. The
  hub's Resume link is now secondary; the status page keeps the primary one.
- Past settle-ups showed `completed_at`'s UTC date (Dec 3 while it was Dec 2 locally).
  Now formatted in local time.

## 2026-12-03: W4a, README and browser demo script (`7c4e8a9`)

**Built:** docs only. The README now leads with the web app: a one-command quick start,
a table of `app.py` options (`--reset`, `--demo`, ports, `--host`), what lives in
`data/`, the seeded people and groups, both test suites, and that Node is needed only to
change the frontend. The phase 1 `demo.sh` section stays, under "Terminal demo".
DEMO.md opens with a 5-minute browser demo for Sushi crew: import the sushi sample, add
the tacos outing (Casey paid $36.00, split evenly among Alex, Casey, Drew), the hub's
"6 payments instead of 8", settle up with a crash on payment 3 (Drew -> Alex $21.22),
inbox 3, Resume, inbox 6 with no DUPLICATE, the `REPLAY` line in
`tail -f data/service.log`, and `pytest tests/test_split.py -v` as proof of the math.
It ends with a "what to do if" table. The `demo.sh` walkthrough follows unchanged.

**Fresh-clone check:** cloned `web-app` into a scratch folder and followed only the
README: venv, `pip install -r requirements-dev.txt`, pytest (234 pass), `npm install &&
npm test` (97 pass). Started `app.py --reset --demo` (on `--port 8100 --service-port
8101`, since my own copy was on 8000/8001) and ran the DEMO.md scenario over HTTP: sushi
from the sample endpoint, tacos typed in, 6 payments with 8 if settled separately, two
identical Approves gave 201 then 200, the crash left delivered x2 / unconfirmed /
pending x3 with 3 in the inbox, Resume logged "retrying with stored token", one
`REPLAY` line, and the inbox ended at 6 with no DUPLICATE. SIGTERM to the app stopped
the service too. Not tested: the GitHub clone URL itself, since `web-app` isn't pushed
from here.

**My decisions:**
- No preload of the demo outings (decision 86): the live add-outing flow is half of
  phase 2, and `--reset` plus redo takes about a minute if I make a typo.
- Approved decisions 87-94 for the rest of W4 as proposed, and 95 with the FNV-1a hash
  only: the avatar token values stay as they are.

**Bugs:** none in the app. The README said the test suite takes about a minute; it
takes about 16 seconds, now "about 20 seconds". During the clone check, my first
`pkill -f "clone/.venv/bin/python app.py"` matched nothing (macOS shows the framework
Python path, not the venv's), which briefly looked like the app leaving its service
running; stopping it by PID showed both exit cleanly.

## 2026-12-03: W4b, wording after a settle-up, draft survives refresh (`5712f53`)

**Built:**
- After a settle-up the app no longer says "All square": requests were sent, but
  paying happens outside the app. The hub and Home say "Everyone's been asked" and
  "Waiting on payments"; "All square" remains only where it's literally true (a zero
  balance among open outings, a settle-up that needed no payments). Outing badges read
  "Sending requests" / "Requests sent"; past settle-ups read "Requests sent".
- A settling or settled outing shows "Blair's share: $28.53" and what each person
  paid, with a "requested" badge ("sending" while it sends), instead of owes/owed.
- The add-outing draft, its step and its Save `client_key` are kept in
  `sessionStorage` (new `draftStore.js`, every access guarded), so a refresh picks up
  where you left off with a "Start over" link. Cleared on Save and on Cancel. A
  refresh keeps the router's location key, which is how the flow tells a refresh
  (always restore) from opening the flow again from a hub for another group (fresh).
- Step 4's "Running totals" is now "Each person's share so far".
- API: `requests_sent_count` per group on Home; `settle_up.requested_person_ids` on
  outing detail. 1 new pytest (235 total), 14 new vitest cases (111 total).

**Results:** a headless-Chrome walk-through on a reset `--demo` app (scratch data
folder, ports 8200/8201): import the sushi sample, refresh on step 4 (draft, totals and
the "picked up your draft" note come back), add an item row after the restore (no
duplicate React key error), two Save clicks in one tick made one outing, the draft was
gone after Save. Then tacos, a crash on payment 3 (outing shows "sending"), Resume,
and at 1280px and 375px: hub and Home say "Everyone's been asked" and never "All
square"; sushi shows "Blair's share: $28.53 · requested" and no badge for Alex; tacos
shows Drew and Casey requested and Alex not. No horizontal scroll, no console errors.

**My decisions:** approved 87-89 in the plan.

**Agent change to the plan (needs my review):** the plan put "requested" beside
everyone on a settled outing. The agent noticed that's false for tacos: Alex's share is
$12.00 but Alex was never asked, because the settle-up netted it against what Alex is
owed. "requested" now appears only beside people who were sent a request in that
settle-up; the API takes them from `split.split` on the stored event. Recorded in
decision 88 as provisional.

**Agent catch at build time:** keeping only the draft in storage would have reopened a
duplicate-outing path. If Save's response is lost and the user refreshes and saves
again, a key made fresh on load would create a second outing. The key now lives with
the draft and is made on the review screen before any click (not in the click
handler), so a same-tick double-click and a refresh both resend it.

**Bugs:** none in the app. In the walk-through script: label lookup by substring
("Name" vs "Group name") and a regex that expected a space where `innerText` puts a
newline between flex items. The screenshot showed the page was right; the checks were
fixed. One shell cleanup command (`rm -rf` on a variable path) was blocked by a safety
check and was not needed.

## 2026-12-03: W4c, an unplanned crash for the demo (`c47325f`)

**Built:**
- `service.py --delay-ms N`, off by default. After a payment request is committed,
  the service waits N ms before answering. A runner killed by hand during that wait
  dies in window C: the request is saved, and the runner's step is still `IN_PROGRESS`.
  Only 200 answers (new and replayed) wait; the inbox, 400s and 422s don't. The dedup
  check, the schema and every response byte are unchanged, and with 0 the code path is
  the old one. **Core change, approved as decision 90.**
- `python app.py --demo-slow` = `--demo` plus a 2 s delay, and a startup line with
  `pkill -9 -f runner.py`.
- A runner killed by a signal (exit code -9) shows as stopped, with Resume and
  "Sending was stopped from outside (signal 9)".
- `tests/test_unplanned_crash.py`, 5 tests (240 total): the delay changes no
  response; the inbox and refusals aren't delayed; no delay without the flag; the
  runner killed mid-wait then resumed gives exactly 6 requests with 6 distinct keys
  and one `REPLAY`; the same through the app, with the "stopped from outside" message.
  No existing test file changed.

**Results:** with the real command on a `--reset --demo-slow` app (scratch data):
`pkill -9 -f runner.py` 5 s into a 6-payment settle-up left delivered x2 /
unconfirmed / pending x3 and "stopped from outside (signal 9)". After Resume all 6
were delivered. The service log read "client gone before the response (request was
recorded)" then one `REPLAY` line, and the service DB held 6 requests with 6 keys.
`demo.sh` still gives 6 (dedup on) and 7 (off). The new tests passed 5 runs in a row.

**My decisions:** 90-93 as proposed.

**Bug: the "client gone" line never printed (found before commit).**
- *Symptom:* a manual probe with `curl -m 0.3` against a 1.5 s delay. The service
  logged a normal `POST ... 200` for a client that had already gone, and no "client
  gone" line.
- *Cause:* the plan assumed a write to a closed connection raises `BrokenPipeError`.
  It usually doesn't: the first write after the peer closes succeeds into the kernel
  buffer, and the error (if any) comes later. So the `except` never ran.
- *Fix:* after the wait, the service checks the socket first. The request was read in
  full, so a readable socket with zero bytes means the client closed. Rerunning the
  probe gave the one line and no 200. Decision 91's wording updated to match.

**Other bug, in a test helper:** the new app test saw "sending" right after
`RunnerPool.wait_all()`. That helper returned when the runner *process* exited, but a
settle-up counts as running until its waiter thread has *recorded* the exit code (by
design, so the page never shows a gap). The W3 tests had been passing because that
thread usually wins the race. `wait_all` now waits for the pool to empty.

## 2026-12-03: W4d, celebration, avatar colors, state audit, DESIGN.md (`adadfd3`)

**Built:**
- When the status page sees a settle-up finish, the headline reads "Everyone's been
  asked! 🎉" with a 1-second CSS confetti burst in token colors (no library). It
  celebrates if the page saw the settle-up unfinished, or arrived straight from
  Approve. It does not replay on refresh or when opening a finished settle-up. Under
  "reduce motion" there's no confetti; the 🎉 stays.
- Avatar colors come from an FNV-1a hash of the name (top bits pick one of the six
  existing tokens; values unchanged). Alex, Blair, Emery and Harper, who were all pale
  blue, now get four different colors; Pizza night's three are distinct.
- DESIGN.md now says laptop-first with phones usable (decision 74, S8), and records
  the W4 wording ("Everyone's been asked", not "All square") and the celebration rule.
- 9 new vitest cases (120 total); pytest unchanged at 240.

**Results:** headless Chrome on a reset `--demo` app (scratch data): confetti after
clicking Approve, gone after a second, not replayed on refresh; with reduced motion
emulated, no confetti and the 🎉 shown; the three audit fixes below render; no
unexpected console errors.

**My decisions:** 94 as proposed; 95 with the hash only, no token re-tuning.

**Plan claims corrected:**
- The plan said FNV-1a would spread the seven Sushi crew members over all six colors.
  It doesn't: plain FNV-1a gives five colors with two shared pairs (Blair and Gray
  peach, Casey and Emery lilac). Reaching six would need a tuned seed or per-group
  assignment, beyond the approved change. The top-bits mapping was chosen over
  `hash % 6` because it keeps pale blue out of the Sushi crew entirely (the original
  complaint) and gives Pizza night three different colors.
- Celebration timing: the first version only celebrated "sending" -> "completed".
  Without `--demo-slow` a runner sends 6 requests in well under a second, so the
  status page's first read after Approve, or the read after Resume, can already say
  "completed" and the moment would be missed. It now also counts "interrupted" ->
  "completed", and arriving from Approve (a router hint cleared after first use).

**State audit.** Every page was checked for not-found ids, empty data, and every
`/api` call answering 500 (faked in the browser). Every page showed a friendly
message, and errors had Try again.
Fixed (small):
- `/groups/999/settle-up` showed the raw "No such group" with a pointless Try again;
  now the same friendly not-found as the hub.
- Approve for a group with no outings said "every outing is already in a settle-up";
  now "Nothing to settle yet: this group has no outings."
- A missing settle-up had no way out; now "See your groups".

Not fixed, for later (more than a small fix):
- **Status page loses its data on one failed poll.** `useApi` sets `data` to null on
  any error. If one 1-second poll fails while sending (for example the app restarts),
  the whole status page is replaced by an error card instead of keeping the last
  known statuses with an inline error, which is what the page's code expects. Try
  again recovers it. The fix belongs in `useApi` (keep data on error for the same
  path), but that hook serves every page, so changing it means re-checking each one;
  left for after the demo.
- Loading states were checked in code only (every page renders a `Loading` while its
  data is null); they flash too fast on localhost to capture.

- 2026-12-03: Celebration made big enough to see across a room (`166e8d7`): full-window two-cannon canvas confetti (about 200 pieces, 2.8 s, token colors, hand-rolled), once per settle-up; reduced motion gets a one-time scale-in of the 🎉 heading; jsdom added as a test-only devDependency for the mount-once and reduced-motion tests.

## 2026-12-03: X1 group insights and awards (`d95cdc6`, branch `stretch/insights` off `demo-ready`)

**Built.** `insights.py`, a pure function from a group's history to a dict: total
spent, per-person spend (each outing's own split.py shares added up), outings
attended and fronted, average tip, payments saved by netting per settle-up and in
total, and five awards (Card Down, Always There, Big Appetite, Sharing Is Caring,
Netting Hero). `GET /api/groups/<id>/insights` serves it read-only. The hub has a
collapsed "Group insights" card with stat tiles, each settle-up's saving, who spent
what, and award cards on the amber accent. `split.netting_counts` (separate vs
netted counts, using `split()` as is) is new in the engine; the hub's existing
"instead of 8" count now uses it too.

`--demo` / `--demo-slow` seed a **Roommates** group (Kai, Lane, Morgan, Noor, Quinn)
from `tests/fixtures/groups/roommates_history.json`: 9 outings over Sep-Nov 2026,
the first 8 in 3 completed settle-ups inserted straight into `app.db` with a new
`seeded` flag. They never touch runner.py or the service: a fresh `--demo` run
showed 0 rows in the service's `payment_requests` and no `runs/` folder. Their
status pages say "Sample, never sent".

**Owner decisions.** Netting Hero is a group award (we don't record who approved).
Big Appetite shows total over count, not a rounded average, to keep money rounding
inside split.py. Seeded settle-ups are labeled as samples rather than hidden.
Sharing Is Caring was added from the proposed extras. Even splits don't count
toward it, which the owner accepted. Overrode my tip base: average tip uses the
**pre-discount** item subtotal (how restaurants tip), so sushi is 2340 ÷ 11700 =
20.0%, not 23.4%; Roommates is 17.7%. Decisions 96-103.

**Hand-worked first.** The Roommates amounts were chosen so every share is whole
cents, and the owner checked the expected winners and savings (27 separate → 11
netted, 16 saved) before any test was written. While writing the answers out, I
found that my first Sharing Is Caring count (Morgan alone, 7) was wrong: with the
discount line excluded it is a Lane/Morgan tie at 8. One test was wrong as first
written ("no saving" with two outings paid by the same person, which do net 2 → 1)
and was fixed to use no settle-up. Two vitest assertions were wrong (avatar
initials inside the winners' text; `await act` flushes the mocked fetch before the
loading state can be seen); the components were fine.

**Tests.** pytest 240 → 270 (17 in `test_insights.py`, 13 in
`test_demo_history.py`); vitest 129 → 141 (`insights.test.js`). Existing tests
unchanged.

## 2026-12-03: Fix: only members can change a group (`e0f3466`)

**Bug.** Viewing as Alex, opening `/groups/4` (Roommates) and pressing Add an outing
saved an outing to a group Alex isn't in. **Cause:** the API had no idea who the viewer
was. "Viewing as" lived only in the browser's localStorage and no request carried it,
so no write could check membership. The hub showed the buttons to everyone, and the
server accepted every write.

**Fix (decision 104).** The frontend sends `X-Viewer-Id` on every request (one place,
`api.js`). `require_member` in `app.py` guards save outing, invite, Approve and
Resume: 403 for a non-member ("You're not in this group…") or a missing/unknown viewer
("Pick who you are…"), checked after body validation and before anything is written.
Creating a group must include the viewer. Reads, preview and receipt-total stay open.
Non-members see the hub read-only with a note. Approve and Resume pages show the note
instead of their button, and add-outing step 1 lists only the viewer's groups.
**Owner decisions:** reject writes with no header (strict, so a forgotten header fails
loudly), and gate mutations only, not preview.

**Failing first.** `tests/test_membership.py` ran against the unfixed code: 11 failed,
3 passed (the 3 were members succeeding and reads staying open). Non-member writes
returned 201/200/202, and Resume of a finished seeded settle-up returned 409 instead of
403. The vitest hub test was also run against the old `GroupHub.jsx` and failed.

**Existing tests.** No assertion changed. The phase-2 test clients get a default viewer
(Alex, in all three seed groups) via a `viewing_as` helper; `test_create_and_get_group`
sends Indy for its Indy/Bob group. One X1 test resumed a seeded Roommates settle-up as
Alex expecting 409. It now gets 403 first, correctly, so that request is sent as Kai
(a member), keeping the 409 check. Phase-1 tests untouched.

**Tests.** pytest 270 → 284 (14 in `test_membership.py`); vitest 141 → 146
(`membership.test.js`).

## 2026-12-04: Hub tabs (`99610f6`)

**Built.** The group hub was one long scroll. It now has a header and three tabs
(decision 105).
- **Header:** group name, avatars, the viewer's balance line ("You owe $19.00 · 1 open
  outing"), the payment count ("6 payments settle everything (instead of 8)"), and
  Settle up, or the not-a-member note.
- **Outings tab (default):** Add an outing, open outings, the who-pays-whom preview and
  everyone's balance, then settled outings.
- **History tab:** past settle-ups, including the "sample" ones.
- **Insights tab:** the insights panel, now expanded with no toggle.

The tab lives in `?tab=`. Each click pushes a history entry, so back, forward and
refresh keep it. The tabs follow the ARIA pattern (roving tabIndex, ←/→/Home/End). A
tab mounts on its first visit and stays mounted while hidden, so Insights fetches once.
No API or engine changes.

**Owner decision.** The spec didn't place "Everyone's balance" and the settle-up
preview. The owner chose to keep both in the Outings tab, between the open and settled
lists, with a one-line payment count in the header.

**Interrupted mid-build.** The work in progress was stashed ("hub tabs WIP") while the
owner switched to `main` (which gained README commit `25d0371`) and back. It was
restored with `git stash apply`; the stash itself was left in place for the owner to
drop.

**Tests.** vitest 146 → 154. In `insights.test.js` the toggle tests became
fetch-on-mount tests (net −1). The new `hubTabs.test.js` covers the default tab, the
URL, a deep link to `?tab=insights` fetching once, back and forward, an unknown tab,
the keyboard, and the ARIA wiring. pytest unchanged at 284.

## 2026-12-04: DEMO.md walkthrough (`0b85ede`)

**What changed.** DEMO.md is now a hands-on walkthrough for someone with
no context, in nine sections: quick start, groups and Viewing as, adding an outing
(sushi itemized and tacos even), the hub and its tabs, settling up, insights and awards
on Roommates, breaking it on purpose (the crash chip, `--demo-slow` with
`pkill -9`, the negative control, which log shows what), tests, and limitations. Each
step says what to click and what you should see. The README links to it as
"Walkthrough: DEMO.md" at the top of Quick start.

**Owner decision.** The old presenter script (timings, "Say:" lines) is dropped. It
stays in git history at the `demo-ready` tag.

**How it was checked.** The whole walkthrough was run end to end on a fresh
`--reset --demo` in a scratch data folder, and every number was taken from API
responses, the service log, the runner logs and the inbox page. Where the outline or
the old doc disagreed with that run:
- The negative control is 4 requests instead of 3 (Drew asked twice), not "2 where 1".
- The "Outings even split" sample has 6 receipts. The sushi sample shows as "Sushi
  dinner".
- Settle-ups 1-3 are the seeded Roommates ones, so the live Sushi settle-up is #4
  (`data/runs/settle-up-4.*`).
- Settle up sits in the hub header now, not under the preview. The header drops the
  balance line once nothing is open.
- Netting Hero appears on Sushi crew only after the settle-up (nothing is saved
  before one). Sushi crew's total spent is $167.66.
- An even-split receipt's name comes pre-filled as "Receipt", so it doesn't need to be
  typed.

No code changes. pytest 284 and vitest 154, unchanged.

## 2026-12-04: S-A Mark as paid (`d7152e7`)

**What was built.** On branch `stretch/mark-paid`, off `main` at `1d19b35`. A
delivered payment request can be marked paid by its payer or its payee, and undone,
so a group can finally reach "All square" after a settle-up. Marks live in a new
STRICT `payment_marks` table in `app.db`, keyed by (settle-up, runner step position).
The routes are `PUT` and `DELETE /api/settle-ups/<id>/payments/<position>/paid`. The hub
says "Waiting on payments · N of M paid" and lists the requests still open, each with
Mark paid. The last mark turns it into "All square" with the existing confetti, once.
The status page shows "✓ Paid" with who marked it. Outing detail shows a "paid" badge
and "Everyone's paid". Nothing in `split.py`, `runner.py` or `service.py` changed.

**Why no client key here.** Approve *creates* a settle-up, so a repeat needs a key to
recognize itself (decision 51). Marking paid only *sets a state*, and the URL names that
state. Sending "this is paid" twice leaves it paid, and the table's primary key allows
one row per payment, so idempotency comes from the shape of the request itself.

**Why no balance changes.** An outing leaves the running balances as soon as it is
approved into a settle-up (decision 81), so paid marks only change the after-settle-up
wording. No new money math anywhere.

**Owner decisions.** 106-112 approved as recommended: current-state table; PUT/DELETE
with no client key; payer or payee only, either can undo; seeded samples excluded from
"N of M" and refused; group-wide count; the waiting line also shown in the hub header
when open outings exist; outing detail wording. The owner hand-wrote
`tests/fixtures/groups/group_two_outings_paid.json`: Blair, Casey, Emery and Gray
paid, with Drew ($21.22) and Finley ($17.99) still open, and Gray refused on Drew's
payment. The app matched it on the first run, and again over real HTTP against a live
app.

**Things found on the way.**
- The existing hub component tests mock the balances API without the new fields, and
  the hub crashed on `unpaid_payments.length`. The hub now treats missing progress
  fields as empty, so those tests pass unchanged.
- An existing vitest test pins decision 87's old wording (`nothingOpenWords(6)` =
  "Everyone's been asked"). To keep existing tests unchanged, the hub and Home use a new
  `paymentsWords(sent, paid)`. The old function stays for the zero-payment case, and
  its >0 branch is no longer used by any page (left for the owner to retire).
- Home's `requests_sent_count` used to include seeded settle-ups. It now excludes them
  (decision 109); no test depended on it.

pytest 294 (was 284), vitest 165 (was 154).

## 2026-12-04: Fix: hub tabs showed every panel at once (`370446f`)

**Bug.** On the group hub, the Outings / History / Insights tabs switched their selected
state, but every panel already visited stayed on screen.

**How the cause was found.** GroupHub.jsx has only the tabbed layout. The "more changes"
commit (`2fc3206`) and the PR #3 merge left no copy of the old single-page layout:
GroupHub.jsx, Tabs.jsx and app.css are identical to the tabs commit `99610f6`. Panels
mount on first visit and then stay mounted with the `hidden` attribute (decision 105).
`TabPanel` also has the `.stack` class, and `.stack { display: flex }` is page CSS,
which beats the browser's built-in `[hidden] { display: none }`. So a hidden panel
still showed as flex.

**Why the tests missed it.** `hubTabs.test.js` checks `panel.hidden`, which only reads
the attribute. And vitest swaps CSS imports, even `?raw`, for empty strings, so no test
ever ran with app.css loaded. A probe showed that a hidden `.stack` element computes to
`display: flex` once app.css is in the document.

**Failing test first.** `frontend/src/hubPanels.test.js` reads `tokens.css` and
`app.css` from disk into a `<style>` and checks which panels are actually displayed:
each tab in turn, revisits after all three are mounted, and `?tab=history` on load. On
the old CSS both tests failed (`['outings', 'history']` showing together).

**Fix.** One rule in app.css: `[hidden] { display: none !important; }`, so the
attribute always hides whatever class sets display. Panels stay mounted, so Insights
still fetches once. `frontend/dist` rebuilt; a second build gives the same file names,
so dist matches the source. No server, API, insights or mark-paid code changed.

pytest 294 (unchanged), vitest 165 (was 163).

## 2026-12-08: X3 checkpoint: scanning with Apple Vision (`6a28199`)

**What was built.** Scan receipt on add-outing step 2. Apple Vision reads the photo on
the Mac, `scan_parser.py` turns the text boxes into a reply, `scan.py` turns that into
a draft with warnings, and the draft fills the normal editor. Nothing is saved, and the
photo never touches disk.

**Decisions the owner made** (113-120). The free local scanner is the default, with
other backends opt-in. The owner added the tip words, the "Discount Total" rule, and
the in-order pairing rules for tilted photos, and wrote all nine check fixtures.

**Things found on the way.**
- On the Yamas photo every summary amount sits beside the *next* label, so matching by
  row gives wrong answers. Pairing in order when the counts match fixes it.
- Items tilt too: $18.00 was nearer to "No Bread" than to "1 Greek omelette". The total
  would still be right, so no flag could catch it; hence the same rule for items.
- The quantity pattern also matches street addresses ("5308 Balcones Drive"), which broke
  the count. Only lines near or below the first price count.
- A form upload would have put big photos in a temporary file, so the photo is the raw
  request body instead.

The four real receipts add up with no flags, but the rules were built around them, so
that is not an accuracy score.

pytest 382 (was 294), vitest 179 (was 165).

## 2026-12-08: X3 checkpoint: accuracy report (`4f8c0e7`)

**What was built.** `scan_eval.py` scores the scanner against the owner's hand-written
labels: four fake receipts (2 dev, 2 test; committed) and four real ones (private).
Result: all money right on 8/8 and silently wrong 0/8. The only miss is one test
receipt's merchant name, left alone because tuning on a test receipt would spoil the
score. Six of the eight shaped the rules, so only the two test ones measure accuracy.

**Two dev misses fixed, failing tests first** (decision 121).
- lone_star_noodle: the first guess was the "-$3.65" format or the discount breaking the
  item count. Printing the box positions showed otherwise: the photo tilts the opposite
  way from Yamas, so every amount, even the total, sat above the word "Subtotal" and was
  read as an item price. Clearly tilted boxes are now straightened first.
- cedar_taqueria: the name was read correctly but with confidence 0.5, which the parser
  skips as background clutter. It is now used when no confident line is above the address.

The owner asked that the 0.1 tilt cutoff, based on one receipt, be re-checked later.

**Things found on the way.**
- The fake photos held GPS coordinates. Re-encoding to remove them changed what OCR read
  on two photos, so the metadata bytes were blanked in place instead.
- On a re-encoded lone_star copy OCR read "Tip" as "IiP", making the tip an item. The
  total still added up; only the subtotal check flagged it. A recording is one reading,
  and the same photo saved differently can scan differently.

pytest 407 (was 382), vitest unchanged.

## 2026-12-09: X3 checkpoint: misread summary labels (`6ae8e15`)

**Why.** Re-saving the fake lone_star photo made OCR read "Tip" as "IiP", so the tip
became an item. The total still added up, and only the subtotal check noticed: on a
receipt with no printed subtotal, the money would have been silently wrong.

**What was built** (decision 122, owner's design). A one-word label one letter from
tip, tax or total is that kind. A new warning, `item_after_summary`, is raised when an
item comes after the first subtotal, tax, tip or total line. Discounts and fees there
are normal, so they don't count. Either fix alone catches the IiP scan. The fixture
`checks/lone_star_iip.json` is that recording; it failed before the change.

**Things found on the way.** None of the eight receipts raises the new warning. A
one-word item like "Top" would now read as tip; the sums would usually flag it.
Report unchanged: all money right 8/8, silently wrong 0/8.

pytest 419 (was 407), vitest 180 (was 179).

## 2026-12-09: X3 checkpoint: near-miss labels only in the summary (`c83a4d6`)

**Why.** The owner tightened decision 122. Read anywhere, the near-miss rule would turn
a one-word item such as "Tap" into a tip.

**What changed.** The rule now applies only in the summary region: at or after the
first subtotal-type line, or, with no subtotal, below the last quantity line. Two new
tests failed first: "Tap" among the items stays an item while "IiP" below is still tip,
with and without a subtotal. The IiP fixture still passes; report unchanged (all money
right 8/8, silently wrong 0/8).

pytest 421 (was 419), vitest 180 (unchanged).

## 2026-12-09: X3 closed (`0567631`)

**Decision.** The owner skipped the Ollama and Claude backends: X3 ships with the free
Apple Vision scanner only. The two backends are listed under "Optional later" in
docs/STRETCH.md; the scanner interface (decision 113) is ready for them.

**Docs.** README and DEMO.md gained a short "Scan a receipt" step (macOS only, the
photo is never saved, warnings never correct), README lists `scan_eval.py`, and DEMO.md's
test counts were brought up to date (they still said 294 / 163). CLAUDE.md's Known
limitations note that a receipt with neither a subtotal nor quantity lines gets no
near-miss label matching, and that scanning needs macOS. STRETCH.md rule 1 now says to
branch off `dev`.

**X3 in total** (`6a28199` to here): Scan receipt on add-outing step 2, decisions
113-122, all money right 8/8 and silently wrong 0/8 on the owner's labels.

pytest 421 (was 294 before X3), vitest 180 (was 165 before X3).

## 2026-12-10: S-C everyday editing (`208ba04`)

**What was built.** Edit and delete an outing before settle-up, saved splits, and a
copy-to-group-chat summary (S4, S7 and S6 together), decisions 123-131.

- **Edit** reuses the add-outing flow: `GET /api/outings/<id>/edit` gives the body
  `PUT` takes, and the flow opens on review with "Save changes". Each outing has a
  revision; a stale edit is refused ("Someone changed this outing") unless it is an
  exact repeat, which is a harmless no-op. That keeps the project's "a repeat never
  makes a second effect" rule while stopping two friends from overwriting each other.
- **Approve** now sends the revisions its preview came from, closing a gap editing
  opened: an outing edited while the Approve screen is open is "Review again", never
  locked in with amounts nobody saw.
- **Delete** is soft (`deleted_at`): a repeat lands in the same state, and a late retry
  of the outing's original Save can't re-create it. Locked outings are refused by the
  API and, underneath, by decision 52's triggers.
- **Saved splits** are named people sets per group, shown beside Everyone and Clear.
- **Summary text** is built in Python (`summary.py`) and checked against the owner's
  `group_two_outings_summary.json`; the browser only copies, with a fallback for plain
  http on a LAN address.

**Owner's decisions.** Soft delete over hard delete; saved splits as named people sets
(not receipt templates); summaries on the group hub and the settle-up page; revision
numbers to close the edit-vs-Approve race.

**Changes from the plan.** The outing views don't carry the revision: two existing
tests compare those views exactly, and tests must pass unchanged, so the revision
comes from a new `/edit` endpoint and the balances view's `open_outing_revisions`.
The `$` formatter is imported from `insights.py` rather than moved. The plan's three
checkpoint commits became one, because the three parts share `app.py` and `store.py`.

**Bugs.** None in the app. The first API smoke run got 400s from a shell quirk (zsh
doesn't split an unquoted `$H` into separate header arguments); with the headers
written out, every endpoint answered as the tests expect.

**Not checked.** The new screens were built and pass their tests, but no one has
clicked through them in a browser yet.

pytest 449 (was 421), vitest 193 (was 180).

## 2026-12-16: S-D group life (`3bc7be2`, `d454acc`)

**Built.** Two parts, two commits on `stretch/group-life`.

- **Activity feed** (`3bc7be2`, on top of the owner's WIP commit `1c89946`; decisions
  132-137). An append-only `activity` table: each line is written in the same
  `BEGIN IMMEDIATE` transaction as the change it describes, so the two commit together
  or not at all, and only on the branch where something changed. A retried Save, an
  edit that's already applied, a second delete, a double Approve, a repeated mark and
  any refusal write nothing. Lines copy the facts of the moment (the title then, the
  amount the runner sent), so a later rename doesn't rewrite history, and triggers
  refuse any UPDATE or DELETE. `activity.py` builds the text, names not "you". The hub
  has a fourth tab, Activity, which fetches again each time it's opened; Roommates gets
  12 sample lines. Checked against the owner's `group_activity.json` (14 actions, 9
  lines).
- **Phone polish** (`d454acc`; decisions 138-141, which did S8). `npm run check:phone`
  drives the installed Chrome (`playwright-core`, test-only) through every page at
  375px as a touch phone and at 1280px. It fails on sideways scroll, clipping, a tab
  bar that doesn't fit, a tap target under 44px, Approve or Resume not pinned, or the
  wrong scan buttons. Fixes: 44px logo, back links, rows and main-text links
  (`.tap-link`); the four tabs share a phone's width; Approve and Resume in the
  add-outing flow's pinned bar; Mark paid fills its row; Take a photo / Choose a photo
  on a touch screen.

**Owner's decisions.** Activity as a fourth tab, with `hubTabs.test.js`'s four
tab-order assertions updated and `hubPanels.test.js` extended to the new panel. The
feed stays group-wide (no "Just me" filter); highlighting the viewer's lines went to
STRETCH.md's optional list. Seeded outings are "added" by the payer of their first
receipt.

**Changes from the plan.** The plan said the new tab would leave decision 105's tests
unchanged; it couldn't, since they pin exactly three tabs, so I stopped and asked. The
Roommates feed is 12 lines, not 13 (9 outings + 3 settle-ups). Fixtures gained an
optional `status` per step. Mark paid "full width" became "fills the rest of its row"
beside its Delivered badge.

**Bugs, and how they were found.**
- The four tabs needed 380px in a 343px bar at 375px, so Activity was half scrolled
  out of sight. The first audit missed it: the tab bar scrolls on purpose, so it was
  excluded from the "cut off" check. A tab-bar check found it. The first fix didn't
  apply because the phone rule came before the base `.tab` rule in the file (same
  specificity, later wins); raising its specificity fixed it.
- My first "pinned" check would have passed a button below the fold, because
  `boundingBox()` is measured from the viewport and an off-screen button has a large
  `y`. It now requires the bar to be `position: fixed` with its bottom on screen, and
  I proved it fails on the old Approve page before restoring the fix.
- In a test, a double Approve built through the `approve()` helper re-read the open
  outings, which were already locked after the first call, so the second request had
  a different body (422). A real double-click resends the same body, so the test now
  captures the outing ids once.

**Known gap.** From a phone over Wi-Fi, the inbox links don't open: the service
listens only on `127.0.0.1`. Fixing it changes `service.py`, so it's documented, not
done.

**Checked in a browser.** The owner clicked through the Activity tab. The phone and
laptop walk is automated, and I looked through its screenshots. Not yet tried on a
real phone.

pytest 476 (was 449), vitest 205 (was 193).

## 2026-12-18: Phone polish 2 (`4a4c3c8`)

**What was built.** Fixes from the owner's first real-iPhone test (8 screenshots), on
`stretch/phone-polish-2` off `main`.
- Hover styles only where a device can hover (decision 143), because iOS keeps
  `:hover` on the last thing tapped.
- The scan note on a phone names the computer.
- Person chips keep their width when tapped.
- Step 4 has Everyone / Clear in each item's header row and one "Save these people"
  under the items.
- A share strip above Back/Next on a phone (decision 142).
- Insights reads well with one outing and is one column on a phone.
- Activity rows are whole-row taps with Today / Yesterday times.
- Mark lines say "as paid".
- `npm run check:phone` gained an audit for each item, and each audit failed on the
  old code first.

**Owner decisions.**
- The strip is avatar + amount, and the full card stays below it.
- Quick picks go in the item's header row, with the price under the name.
- Strip labels use two letters when members share an initial: the initial plus the
  first letter that tells them apart (Bl/Bo, Cm/Cs), since the first two letters can't
  separate Cam and Casey.
- The strip is a fixed two rows, reserved from the first render, with a 44px "…"
  past what fits.
- The strip is hidden at 720px and up, where Back/Next sit right under the full card.
- "Each settle-up" is hidden whenever there's one settle-up. The owner first chose
  "only if it saved 0", then changed it at review. That changed the existing panel
  test (`insights.test.js`), approved; its row checks moved to a new two-settle-up
  case.
- The hover rule is its own decision (143).
- The owner edited `group_activity.json` lines 21 and 23 themselves.
- Scanner noise (items 4 and 5) is a later milestone; the feed keeps names, not "you".

**Bug, and how it was found.** Reading `StepReceipt.jsx` for item 9: "Import a sample
receipt" replaces every receipt in the draft, yet it was offered on receipt 2 of "Add
another receipt", so it would have wiped receipt 1. A failing vitest came first, then
the fix: the import is offered only while no receipt in the draft has amounts
(decision 64).

**Tests that passed for the wrong reason.**
- The first step-4 header vitest found no item cards, so it passed vacuously; it now
  asserts there are two cards.
- The first phone-check audits used the new class names, so they couldn't fail on the
  old code. They now use selectors that exist in both.
- The Insights one-column check can't fail at 375px: three tiles already wrap there.
  The owner's phone (about 402px wide) showed two columns, and the fix is the CSS rule
  alone; the owner confirmed it on the real phone.

**Checked on a real phone.** The owner tested on the iPhone and found nothing wrong.

pytest 476 (unchanged), vitest 231 (was 205).

## 2026-12-18: P1 rebrand and clean up (`06d9fb7`)

**What was built.** The first portfolio milestone, on `portfolio/p1-cleanup` off `main`.
No behavior change: `split.py`, `runner.py` and `service.py` are untouched, and no test
changed.
- **The name Tabby.** It's in the header, page title, README and CLAUDE.md titles,
  DESIGN.md, the tokens.css comment, `app.py --help` and the frontend package. The
  `billSplitter.*` storage keys stay, so nobody loses their Viewing as or a draft.
- **An MIT LICENSE.**
- **Two moves with `git mv`.** `NOTES.md` became this file, `docs/engineering-log.md`,
  with a short intro. `docs/STRETCH.md` became `docs/process/roadmap.md`, rewritten as
  the next steps in order (P1, P2, P3, S-E, P4, X2), optional later, dropped (weighted
  shares; S3, which would change `split.py`) and every merge on `main`'s history.
- **Branch rule.** `main` holds the latest merged work; the graded version is tag
  `final-submission`; work happens on `portfolio/*`, `stretch/*` or `docs/*` branches.
- **Course material removed:**
  - `slides/` (draft text with a submission checklist, and the deck)
  - the class framing at the top of CLAUDE.md
  - the Friday-demo heading and the rehearsal freeze line
  - a pasted chat note at the top of this log
  - "professor", "grader", "classmate" and "projector" wording in the README and this
    log.
- **What stayed:** every numbered decision keeps its number and wording. `demo.sh` and
  `docs/evidence/` are unchanged.

**Owner decisions.**
- The name is Tabby, with the license holder "Aditi Srivastava".
- The `portfolio/*` branch prefix.
- Keep the debug screenshots, and keep the real bills (sushi/Raku, Yamas, the
  even-split outings) as they are.
- No history rewrite.
- The Done list gained PR #1 and PR #2 at review.

**Changes from the plan.**
- **Package name.** The owner asked for `Tabby-frontend`, but npm requires lowercase
  package names, so it's `tabby-frontend`.
- **The roadmap's history.** The roadmap was rewritten in the same commit as its move,
  so git no longer sees a rename. `git log --follow docs/process/roadmap.md` stops at P1;
  its earlier history is at `docs/STRETCH.md`. `NOTES.md` changed little, so
  `--follow` works for this file.
- **PR #5 and PR #6.** Checking the Done list against `git log --merges` showed that
  PR #5 merged S-C into `dev`, and PR #6 brought `dev` (X3 and S-C) into `main`.

**Scrub (reported, not rewritten).**
- No secrets, keys or `/Users/` paths anywhere in the tree or in `git log -p --all`.
- `scan_private/`, `.env`, `data/` and `*.db` were never committed.
- The receipt photos carry no GPS or device data.
- Left as they are:
  - the owner's name in `slides/` history (at `final-submission`)
  - the shell prompt in two debug screenshots
  - the owner's personal email on older commits' author lines

pytest 476, vitest 231 (both unchanged); `npm run check:phone` passes.

## 2026-12-18: P2 README for a stranger (`f3c694b`)

**What was built.** The second portfolio milestone, on `portfolio/p2-readme` off
`main`. Docs only, plus one script. No change to app behavior, `split.py`,
`runner.py`, `service.py`, any test or fixture, or `frontend/dist`.
- **The README, rewritten for two readers.**
  - The top works in 30 seconds: a pitch, a hero screenshot of the group hub, and three
    bullets (exactly-once requests, exact money, Approve safety).
  - The rest is for an engineer: how exactly-once works, with the four crash windows,
    why window C matters and why B and C look the same, and the negative control.
    Then the money, with numbers copied from `sushi_dinner`, `group_two_outings` and
    `greedy_loses`. Then tests, how it was built, limitations and the layout.
  - Every proof claim names its test; all 22 test names were checked against
    `pytest --collect-only`, and every link and anchor resolves.
- **Screenshots.** `npm run screenshots` (`frontend/scripts/screenshots.mjs`) uses
  helpers copied from phone-check and drives a throwaway `--demo` app on 8110/8111. It
  covers adding the sushi outing through the real flow, the hub, Approve with a crash
  on payment 3, the interrupted status page, Resume, and the service's inbox, plus two
  phone shots. There are 8 PNGs, the largest 129 KB.
- **A Mermaid diagram** with every label quoted.
- **Sections moved.** Options became the Quick start table; the terminal demo moved
  under "How exactly-once works"; Components became Project layout; Evidence became
  the bug story; Scope changes was dropped (this log keeps it).
- **DEMO.md fixes.** The Python line, the stale test counts (vitest said 205; it's
  231), and the missing "as" in "marked $7.16 from Casey as paid".

**Owner decisions.**
- The Python version claim depends on a real 3.12 run.
- Every Mermaid label is quoted.
- Every screenshot is checked for paths and usernames.
- "Over 140 numbered decisions".
- The bug story says "caught before it shipped".
- No GIF; the debug screenshots are linked, not embedded.

**What the checks found.**
- **Python 3.12 passes.** The tests ran on uv's standalone CPython 3.12.16 in the
  scratchpad: 476 passed. So the README says "Python 3.12 or newer (tested on 3.12
  and 3.14)", and the command stays `python3.14 -m venv .venv`.
- **Both Homebrew Pythons on this Mac are broken.** `python@3.12` and `python@3.14`
  can't import `pyexpat`: `Symbol not found: _XML_SetAllocTrackerActivationThreshold`
  in `/usr/lib/libexpat.1.dylib`. So `ensurepip` fails and no venv made from them gets
  pip. This Mac's install, not the project. The python.org 3.14.5 in `/usr/local/bin`
  works, and the fresh-clone check used it.
- **A plan claim corrected.** The plan said a plain `python3` here is Apple's 3.9.6.
  It's actually `/usr/local/bin/python3`, 3.14.5; `/usr/bin/python3` (3.9.6) exists
  but comes later on PATH. The README's "a plain `python3` may be the system's 3.9"
  is still true of a Mac with only Apple's Python.
- **Screenshots are clean.** No paths, usernames or temp folder names. The demo-mode
  runner log is below the fold in every shot, and its lines contain no paths.

**Fresh-clone check.** A clone of the local repo with the P2 files on top, set up
outside any venv. `python3.14 -m venv .venv` and the pip install worked. `app.py`
answered `/api/config` with `{"demo":false,"inbox_url":"http://127.0.0.1:8001/inbox"}`,
`/` with 200 text/html, and `/inbox` with "Dedup: ON · No payment requests yet".
Stopping it freed both ports. pytest gave 476 passed in 32.9 s.

pytest 476, vitest 231 (both unchanged); `check:phone` not run (no UI change).

## 2026-12-19: Trim CLAUDE.md (`d15664d`)

**What changed.** Docs only, on `docs/trim-claude-md` off `portfolio/p2-readme` (P2
also touches CLAUDE.md and isn't merged yet). No change to code, tests, fixtures or
`frontend/dist`. CLAUDE.md is loaded on every request, so most of it moved out:
- **`docs/decisions.md`** (40,002 bytes): the whole design decisions table, every row
  unchanged. Checked by extracting the `|` lines of the old section
  (`git show HEAD:CLAUDE.md`) and of the new file: `diff` empty, 145 lines each (header,
  separator, decisions 1-143). The one-line "Status is PROVISIONAL until the owner
  confirms" above the table became a three-status legend (APPROVED, AGENT-DECIDED,
  PROVISIONAL).
- **`docs/limitations.md`** (1,982 bytes): Known limitations verbatim (diff empty),
  heading without "(document, do not fix)", plus a one-line intro.
- **`docs/process/roadmap.md`** (5,276 to 9,793 bytes): the phase 1-4 milestone tables
  verbatim (diff empty) as "History: phases 1-4"; its "How every milestone works"
  rewritten for the builder/PM arrangement; the limitation link points at
  limitations.md.
- **CLAUDE.md** (58,909 to 14,456 bytes): intro, invariants, crash windows, testing
  requirements and every other kept section are byte-identical. How to work and the
  Branch rule were rewritten for the owner's 2026-12-19 decision: a builder session
  builds, a project-manager session approves plans and audits; new decisions are
  appended as AGENT-DECIDED; stop and report for core behavior changes, owner accounts
  or money, history rewrites, merging into main and owner fixtures; new money logic
  gets expected values worked out independently first; the builder commits, the PM
  pushes and opens PRs, only the owner merges. Protect the core stays rule 10, so
  limitations.md's "rule 10: ask first" still points at it.
- **Links.** README (decisions and limitations links, docs/ row; CLAUDE.md row now says
  "rules and invariants"), DESIGN.md ("decisions 138-141 in docs/decisions.md").
  `runner.py` and `summary.py` comments still point at sections that stayed in CLAUDE.md.

**Decisions made (agent, for the PM's audit).** Status legend wording; the roadmap's
per-milestone list rewritten rather than left contradicting CLAUDE.md; README gains
"The full list is in docs/limitations.md"; Design rule 9 drops "(S-D, ..., which did
S8)" and keeps "decisions 138-141"; P2 not added to the roadmap's Done list (unmerged).

pytest 476, vitest 231 (both unchanged); `check:phone` not run (no UI change).

## 2026-12-19: P3 CI on GitHub Actions (`8ede17d`)

**Built.** `.github/workflows/ci.yml`, on every pull request and every push to `main`,
`permissions: contents: read`, no secrets, actions pinned to major versions. Three jobs on
`ubuntu-latest`: pytest on Python 3.12 and 3.14 (`-rs`, so any skip is listed with its
reason); vitest on Node 24 followed by `npm run build` and a check that `frontend/dist`
is unchanged; and `npm run check:phone` with the runner image's Google Chrome, uploading
the screenshots if it fails. README: the CI badge, a line in Tests, a Project layout row.
Decisions 144-147 (AGENT-DECIDED). Branch rebased onto `origin/main` after PRs #10 and
#11 merged, before the commit. No change to code, tests, fixtures or `frontend/dist`.

**Linux, checked in Docker rather than reasoned about.** Docker Desktop was started for
this; the tree was `git archive HEAD`, so git-ignored files like `scan_private/` were
absent, as on a CI checkout.
- python:3.12 (3.12.16, root): `476 passed`, 0 skipped. python:3.14 (3.14.11, as a
  non-root user in a venv): `476 passed`.
- No test needed a skip. The scanner tests use a fake scanner, recorded `vision.json`
  replies and a monkeypatched `sys.platform`; `ocrmac` installs only on darwin through
  its marker in requirements.txt, and `choose_scanner` returns None off a Mac. No
  hard-coded `/opt/homebrew` or `/usr/local` paths in tests or app code.
- node:24 (24.24.0): `npm ci`, vitest 231 passed, `npm run build` left
  `git status --porcelain dist` empty. On the Mac two clean builds were byte-identical
  (shasum of every file) and matched the committed dist. So the dist check went in.
- check:phone: an amd64 python:3.12 container with google-chrome-stable 159 and Node 24
  passed every phone and laptop page. So it got its own job. It needs `.venv` at the
  repo root, because `phone-check.mjs` runs `.venv/bin/python`.
- The workflow parses (PyYAML) and `actionlint` reports 0 errors.

**Not verifiable before a push:** the real runner (x86_64 ubuntu image, its Chrome
version and fonts); the badge shows "no status" until the workflow has run on `main`.

pytest 476, vitest 231 (both unchanged on the Mac).

## 2026-12-19: S-E crash harness (`1172613`)

**Built.** `crash_grid.py` (standard library only): for the real code and six mutants,
one cell per crash point x payment of `tests/fixtures/sushi_dinner.json` (6 payments,
distinct payers). Each cell gets its own temp folder, service subprocess on a free port,
and SQLite files. The crash run must exit 7. Then up to 3 resumes without `CRASH_*`
until exit 0, and both databases are read directly. Mutants are patched copies of
runner.py/service.py (plus an unchanged split.py) in a temp folder, and each patch
target must occur exactly once. Cells run 8 at a time, so 168 runs take about 12 s on
the Mac. `tests/test_crash_grid.py`: 8 fast tests (each patch applies once and
compiles, a missing or repeated target is refused, one window-C cell on the real code
and on M1) and 10 slow ones (the full grid). A `slow` marker deselects them unless
`--run-slow`, and CI runs them in a new `crash-grid` job. README "Crash grid"
subsection. Decisions 148-151 (AGENT-DECIDED). runner.py, service.py and split.py are
unchanged.

**Predictions, written before any mutant ran.** For each code under test, the cells
expected to catch it (A before_intent, B after_intent, C after_effect, D
after_complete):
- real: all 24 PASS.
- M1 new token on retry: C DUP 6/6. A has no token yet, B's first attempt never reached
  the service, and D is skipped.
- M2 no dedup: C DUP 6/6, for the same reasons.
- M3 token saved after sending (the write moved just after the after_effect point): C
  DUP 6/6. B passes because nothing is written before the crash. Caveat noted in
  advance: had the write sat before the after_effect point, no crash point would fall in
  the gap.
- M4 COMPLETED before the effect: B MISSING 6/6 (skipped on resume, never sent) and C
  NORESP 6/6 (the effect is recorded once, but no response is saved).
- M5 lookup removed, key insert kept: C NOFINISH 6/6 (the retry hits the primary key and
  rolls back, so the runner exits 3 forever, but nothing is duplicated).
- M6 started steps skipped: B MISSING 6/6, C INCOMPLETE 6/6.

**Results.** Everything matched except M5: C showed `M M M M M N`, not `N` on all six.
The mechanism was as predicted: the service log shows `IntegrityError: UNIQUE constraint
failed: idempotency_keys.key`, and the runner logs "no answer (Remote end closed
connection without response)" and exits 3 three times. Because the runner never gets
past payment k, payments k+1..6 are never sent, and MISSING ranks above NOFINISH in the
grid's order. Only k=6 has no later payments, so it shows N. The prediction missed that
interaction with the display order. The order was not changed afterwards to make it
match. The PM's independent expectation (real 24/24; M1 and M2 caught only at
after_effect on every payment) agrees.

**Not built.** "Service commits after responding": the grid kills only the runner, so it
could never catch that bug.

pytest 484 passed + 10 deselected in 31-33 s by default (was 476 in 32.6 s); 494 with
`--run-slow` in 43.8 s. vitest 231 (unchanged).

## 2026-12-19: P4 live demo container (`0006b7f`)

**Built.** Everything up to deploying, on `portfolio/p4-live-demo` (stacked on P3 and S-E):
`GET /inbox` passes the service's own inbox page through the app; `app.py --public-demo`
(banner, no scanning, a 256 KB body limit, served by waitress); `live_demo.py`, a
supervisor that starts the app with `--reset` and resets it nightly at 04:00 UTC; a
`Dockerfile` and `.dockerignore`; a CI job that builds and smoke-tests the image. Decisions
152-160, all AGENT-DECIDED.

**Choices.** The proxy is on in every `python app.py` run, so the "inbox links don't open
from a phone" limitation is gone. `create_app`'s default still names the service, so the
tests that pin `inbox_url` pass unchanged. `public_demo` shows up in `/api/config` only in
that mode, for the same reason. The nightly reset lives in the repo (a supervisor), not
in a host's restart schedule. Before any reset it stops the app with SIGTERM (the app
stops its service), then waits until the app's whole process group is gone, so a
runner that was mid-send has exited before anything is deleted. Every start resets, so
there is one code path.

**Bug caught while building.** The new phone-check walk "didn't reach step 2": it looked
for "Import a sample receipt", which step 2 hides once a receipt has amounts (an edit
draft always has them). It now looks for the step heading.

**Not verified here.** Docker Desktop was already running before the session, but its
engine was unreachable ("no route to host" to the VM since 00:45Z), so I couldn't run
`docker build`. I didn't restart it because I hadn't started it. Instead the image's
exact file set (rsync with the `.dockerignore` rules) ran its CMD (`python
live_demo.py`) in a fresh venv built only from requirements.txt. That covered config,
`/inbox` 200 and POST 405, scanning null, banner screenshots, a crash on payment 2 then
Resume (2 rows then 6, 6 distinct keys, no DUPLICATE), a forced reset
(`RESET_EVERY_SECONDS=90`: outings and the live settle-up gone, the seed and the
Roommates feed back) and a clean SIGTERM stop. The CI `docker` job will be the image's
first real build.

pytest 511 passed + 10 deselected (484 + 27 new in `tests/test_live_demo.py`); slow
crash-grid tests 10 passed; `crash_grid.py` real 24/24, all six mutants caught. vitest 235
(231 + 4). `npm run check:phone` passes, now including the public-demo walk.

## 2026-12-19: X2 part 1, accounts on the server (c2bb001)

**Built.** Accounts mode, server side only, on `portfolio/x2-auth-backend` (stacked on
P4). It is on when `FIREBASE_PROJECT_ID` is set and no demo flag is given; otherwise the
app is exactly as before (Viewing as, open reads, `/inbox`). `accounts.py` holds the
switch and the verifier (firebase-admin 7.8.0, imported only in accounts mode). A
`before_request` hook checks the Bearer token and then `app.ROUTE_ACCESS`, which
classifies every endpoint; group-scoped routes resolve their group from the URL before
the view runs, so a stranger's real id and an unknown id get the same 404 and body, and
nothing is read from the body or written. `people.firebase_uid` (unique index, added on
start), `POST/GET /api/me`, an `invites` table (only the token's hash) with create,
look up and accept, "X joined the group" in the feed, filtered Home and people lists,
and no inbox. Decisions 161-169, all AGENT-DECIDED.

**Choices.** firebase-admin over google-auth: it verifies emulator tokens offline,
which part 2's local runs need. It needs no service account for ID tokens, so the
app gives it a credential with no key (without one it fails looking for Application
Default Credentials). X-Viewer-Id is ignored, not rejected, in accounts mode. A route
missing from the access table fails closed (500), and the route walker test fails on
it. A fresh accounts-mode database isn't seeded; an older one keeps its seeded people,
invisible and unclaimable (their names are taken).

**Found while building.** firebase-admin doesn't check `exp` (or any time) on emulator
tokens: an expired emulator token verified fine. `accounts.checked_claims` checks the
expiry itself, with a test. The first walker run failed: its "any signed-in caller"
probe accepted the real invite as Sam, the stranger, who then saw the group. That's
correct behavior, so the walker now uses a separate caller for those routes.

**Exactly once, signed in.** A member's Approve with the runner's environment armed for
a window C crash on payment 3 (the demo control is off outside demo mode, so the test
patches `settleup.runner_env` for the first start only), then Resume by another member:
the service holds exactly the fixture's 6 payments, with a REPLAY. Four concurrent
Approves with one key create one settle-up.

pytest 536 passed + 10 deselected (511 + 25 new in `tests/test_accounts.py`); slow
crash-grid tests 10 passed; `crash_grid.py` real 24/24, all six mutants caught; vitest 235
unchanged (no frontend change). Core files and fixtures unchanged against `origin/main`.

## 2026-12-20: X2 part 2, sign-in in the browser (bce1ffa)

Branch `portfolio/x2-sign-in` (from part 1, now merged as #15). The browser half of
accounts mode. Viewing-as mode is unchanged: every existing vitest, pytest and
check:phone page passes as before.

**Built.** `firebase` 13.5.1 (modular `firebase/app` and `firebase/auth`), imported only
by `frontend/src/firebase.js`, which `Account.jsx` loads with `import()` once
`/api/config` says accounts: its own 117 KB chunk (34 KB gzip), not preloaded; the main
chunk went from 345,723 to 358,727 bytes for the new screens. Sign in (Google, or email
and password), Finish signing up (the suggested name, a 409 shown on the field), Sign out
in the top bar, Invite friends on a member's hub, and `/join/<token>`. While signed out,
the URL you opened shows Sign in in place, so an invite link comes back to Join with no
redirect state. `api()` sends the ID token and no `X-Viewer-Id` when a session is set; a
401 gets one forced refresh and one retry, then Sign in. On the server,
`accounts.web_config` (env vars `FIREBASE_API_KEY`, `FIREBASE_AUTH_DOMAIN`) feeds
`/api/config`, and `accounts.emulator_refusal` stops accounts mode with the emulator
variable off loopback. `npm run e2e:accounts` (firebase-tools 16.0.1 as a devDependency,
`frontend/firebase.json`, project `demo-tabby`) and a CI job `e2e-accounts`. Check:phone's
`audit` moved to `scripts/layout-audit.mjs` so both scripts share it. Decisions 170-176.

**Found while building.** The brief expected the e2e run to need Java, and this Mac has
none; but the Auth emulator in firebase-tools runs on Node (only Firestore and other
emulators need Java), so the real end-to-end run, Google popup included, passed here.
Before finding that, the walk was first run against a small local stand-in for the
emulator's REST API (not committed), where the real firebase-admin verified its unsigned
tokens. Approve's preview says "You pay Sam" to Alex, not "Alex pays Sam"; the script
had the wrong wording until the first run.

pytest 557 passed + 10 deselected (536 + 21 new in `tests/test_sign_in.py`); `crash_grid.py`
real 24/24, all six mutants caught; vitest 257 (235 + 22 new in `accounts.test.js` and
`accountScreens.test.js`); check:phone all pages pass; e2e:accounts all 7 steps and 20
layout checks pass; two builds give identical `dist`. Core files and fixtures unchanged
against `origin/main`.

## 2026-12-20: P5, two runtime modes

**Built.** One codebase and one image, `TABBY_MODE=product|showcase` (owner decision, 177).
`app.py --product` (accounts required, no demo features, no scanning, waitress, 256 KB limit;
178); `serve.py` as the container entry, the product supervisor reusing `live_demo.py`'s
helpers, with a nightly cold backup (179, 182, 183); `--resume-on-start` / auto-resume
through the same `start_runner` as Resume (180); `GET /api/people/<id>/requests` and the
"Requests to you" page (181); one Dockerfile with firebase-admin (184); both modes in the CI
docker job (185); `docs/operations.md` for backup and restore. Milestone commit: eca6abf.

**Why cold backup.** Three kinds of SQLite file change independently; a live copy could
disagree about whether a payment was sent. Stopped, they are copied at one instant, and
auto-resume plus the saved tokens finish anything that was mid-send.

**Found while building.** The first phone-check run failed with "no request row": the app
serves the committed `frontend/dist`, which was stale until `npm run build`. A supervisor
that restarts an app exiting with a settings error would loop forever, so `serve.py` exits
when the app exits with code 2. `/api/scan` needs a token in accounts mode, so the CI curl
for it can't run; scanning off in product is a pytest check instead. Ran the real image
locally in both modes: product refuses without Firebase settings, serves with accounts and
no inbox, backs up every 20 s and keeps data across a restart; showcase is unchanged.

pytest 586 passed + 10 deselected; `crash_grid.py` real 24/24; vitest 261; check:phone and
e2e:accounts pass. Core files and fixtures untouched.

## 2026-12-20: Docs, run locally

**Built.** The owner chose to keep Tabby local for now (decision 186, APPROVED). The README's
placeholder "after deploy" links now point to the local Quick start and the showcase's
`docker run`; the Two modes and Accounts sections say how to try product mode with no
Firebase project (`app.py --product` against the Auth emulator, on 127.0.0.1); the roadmap,
CLAUDE.md and docs/limitations.md say deploying is optional and what local-only means (one
computer for product mode, Wi-Fi only for Viewing as, nightly jobs only while running).
Checked by hand: `--product` with the emulator starts, `/api/config` says accounts, an
unsigned `/api/groups` is 401. pytest 586 passed + 10 deselected; no code changed. Commit: f9171f6.
