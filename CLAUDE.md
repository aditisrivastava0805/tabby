# Tabby: a Group Bill Splitter on a Crash-Resilient Payment Requester

A group bill splitter built on a crash-safe payment-request core, in phases:

- **Phase 1 (done):** a Python core. A split engine turns an event (one or more shared
  receipts) into exact shares and the fewest payments; a runner sends each payment
  request to a mock HTTP service exactly once, recovering correctly if it crashes
  mid-request.
- **Phase 2 (done):** a warm, polished web app on top of that core, so friends can
  create groups, add outings and receipts, see who owes what across outings, approve
  the split, and send payment-request notifications.
- **Phases 3 and 4:** stretch features and portfolio work, one milestone at a time, in
  the order in `docs/process/roadmap.md`.

The core is the tested foundation. The app is a new layer on top of it; it does not
replace or rewrite it.

The owner is comfortable with Python and React but new to the systems concepts here.
Explain the "why" behind each design choice in plain language.


## What this project must demonstrate

1. **Exactly-once sending (phase 1, unchanged).** When an external operation
   **succeeds** but the runner **crashes before recording completion**, the runner
   retries with its **original idempotency token**, and the service produces **no
   duplicate effect**. Concretely: the runner asks Bob for $12.50, the service records
   it, the runner dies before writing that down; on restart, Bob must not get a second
   request. A demo that crashes *after* the completion record is written proves nothing
   beyond checkpointing; never present that as the main demo.
2. **A correct split engine.** Every cent accounted for, everyone settled to zero, with
   the fewest possible payments.
3. **The same guarantee one layer up (phase 2).** A double-click, a refresh, or a retried
   browser request on Approve / Settle up never creates a second settle-up or sends
   anything twice.

"Exactly-once" here means at-least-once delivery plus deduplication. Neither side
achieves it alone.

## Terms

- **Group:** a set of people who split outings together. A person can be in many groups.
- **Outing (event):** one occasion in a group, with one or more receipts.
- **Receipt:** exactly one payer (the person who paid the bill), and either items (each
  with a price and the people who shared it) plus tax and tip, or a total split evenly.
- **Payer** (in a payment request): the person who **owes** money.
- **Payee** (in a payment request): the person **being paid back**.
- **Payment request:** one instruction "payer owes payee N cents": one runner step, one
  service effect, one notification in a friend's inbox.
- **Settle-up:** one run that sends the fewest payment requests covering all of a
  group's unsettled outings.
- **Viewing as:** the demo identity picker. It chooses whose groups and balances the
  app shows. It is **not** authentication.

Note: a receipt's payer is a payee in settlement. The person who paid the bill is owed.

## How to work in this repo

1. **One milestone at a time.** Implement only the current milestone. When it is done,
   stop, explain what was built and why, and wait for approval before starting the next.
2. **Plan before code.** Use plan mode for each milestone: propose files, data model,
   API endpoints, pages and tests first, and wait for approval before writing anything.
3. **Ask before deciding.** Any design decision not already recorded in this file needs
   the owner's approval. Present the options and a recommendation; do not pick silently.
   Decisions marked `PROVISIONAL` must be confirmed in the plan of the first milestone
   that depends on them.
4. **Commit at every checkpoint.** A checkpoint is any finished, working chunk: a
   milestone, an approved round of changes, a fix, a docs update. One commit per
   checkpoint, with all tests passing. Do not commit unapproved work.
5. **Keep it small.** The simplest code that is correct. No features beyond the current
   milestone.
6. **Update this file** when a decision is approved or changed, and update the
   "Current milestone" line.
7. **Keep docs/engineering-log.md.** After each milestone commit, append a dated entry: what was built,
   decisions the owner made or overrode, any bug and how its cause was found, and the
   milestone's commit hash. A commit can't contain its own hash, so commit the entry
   right after the milestone as a follow-up commit, `Notes: <milestone>`.
8. **Branch.** Work on portfolio/*, stretch/* or docs/* branches. Never merge into or push main (see
   Branch rule); the owner opens PRs and merges on GitHub.
9. **Design.** All UI follows `DESIGN.md` and uses only the variables in
   `frontend/src/tokens.css`. No new colors, fonts, shadows or radii without asking.
   Every page needs its empty, loading and error states. Every page works at laptop
   width (1280px) and on a phone (375px): no horizontal scroll, nothing cut off, tap
   targets at least 44x44, the main action within thumb reach (S-D, decisions
   138-141, which did S8). Run `npm run check:phone` in `frontend/` before a commit
   that changes the UI.
10. **Protect the core.** Do not change the behavior of `split.py`, `runner.py` or
    `service.py` without asking first. Their existing tests must keep passing
    unchanged. The app calls them; it does not reimplement them.

## Out of scope: do not implement

- Custom binary WAL or any hand-rolled log format
- Concurrency in the runner: it stays strictly sequential, one step at a time, in
  order. The mock service is multi-threaded (decision 44) and the app server may serve
  requests concurrently, but only one settle-up runs per group at a time
- CRC or checksum-based corruption recovery
- Rust; non-Python backend code (the frontend is React, decision 46)
- Multiple runners sharing one database
- Real payments, real payment providers, or real notifications (SMS, email, push)
- Real accounts, login or authentication, until milestone X2
- Receipt scanning (OCR or a model), until milestone X3
- Multiple currencies
- Editing an outing after it is part of a settle-up (decision 52)
- Actions on the mock service's inbox page (it stays read-only)
- External CDNs: every font, CSS and JS dependency is bundled into the build

If a task seems to need one of these, stop and say so instead of building it.

## Architecture

| Component | Job | Phase |
|---|---|---|
| Split engine (`split.py`) | Pure function: event in, shares and payment list out. No database, no HTTP | 1 |
| Runner (`runner.py`) | Calls the engine, sends each payment request in order, records results in its own SQLite file; crash injection | 1 |
| Mock service (`service.py`) | Records payment requests; dedupes by idempotency token; read-only inbox page; own SQLite file | 1 |
| App API (`app.py`, Flask) | JSON API for groups, people, outings, receipts, balances and settle-ups. Calls the engine for splits and balances; starts the runner for settle-ups. Serves the built frontend | 2 |
| App database (`app.db`, SQLite) | Groups, people, memberships, outings, receipts, items, settle-ups | 2 |
| Frontend (`frontend/`, React + Vite) | Pages and the guided add-outing flow. Displays and collects input only; no money calculation in JavaScript beyond displaying values from the API | 2 |
| Tests | Phase 1: subprocess crash tests and fixtures. Phase 2: API tests with Flask's test client, plus subprocess settle-up crash tests | 1, 2 |

Flow: browser -> Flask API -> (split.py for splits and balances; runner.py subprocess
for settle-ups) -> mock service -> each friend's inbox.

There is no separate recovery component. Recovery is the normal runner loop
encountering a step that is already `IN_PROGRESS`; in the app, "Resume" starts the
runner again on the same run database.

## User workflow (phase 2)

Adding an outing is a guided flow with Back and Next on each screen:

1. Pick or create a group, and invite friends (seeded demo accounts).
2. Add the receipt: type the items, or import a sample receipt (one of the hand-checked
   fixtures). Later, "Scan receipt" (X3) fills this same screen.
3. Receipt results: items, tax, tip and discounts, with a check against the receipt's
   printed total.
4. Who had what: tap people on each item; live per-person totals.
5. Review and approve: each person's breakdown and the payments to send. Nothing is
   sent before Approve.
6. Send notifications: each request's live status (pending, sending, delivered), Resume
   after an interruption, links to each friend's inbox.

Pages: Home (your groups and balances), Create/edit group, Group hub (a header with
the viewer's balance and Settle up, then Outings / History / Insights tabs, decision
105), Add-outing flow, Outing detail, Settle-up status.

## Branch rule
main holds the latest merged work; the graded version is tag final-submission (7ef01fc).
Work on portfolio/*, stretch/* or docs/* branches off main. Never commit to, merge into
or push main; the owner pushes and merges PRs with merge commits.

## Step lifecycle (runner, unchanged)

`PENDING -> IN_PROGRESS -> COMPLETED`

For each step, in this exact order:

1. In one transaction: set status `IN_PROGRESS` and save the idempotency token.
2. Send the request with that token.
3. Service applies the effect and stores the token + response, atomically.
4. Runner saves the response and sets status `COMPLETED`.

## Crash windows (runner, unchanged)

| Window | Runner DB says | Effect happened? | On restart |
|---|---|---|---|
| A. Before intent is written | `PENDING`, no token | No | Start the step normally |
| B. After intent, before request arrives | `IN_PROGRESS`, token T | No | Retry with T; service does it for the first time |
| **C. After service applied it, before completion saved** | `IN_PROGRESS`, token T | **Yes** | Retry with T; service returns the saved response |
| D. After completion saved | `COMPLETED` | Yes | Skip |

B and C are indistinguishable to the runner, so recovery must be safe in both: always
retry with the original token. **Window C is the project's main demo.**

## Correctness invariants

Never violate these. If a change would, stop and flag it.

Runner and service:

- The token is durably saved **before** the request is sent.
- A retry reuses the stored token. Never generate a new token for an `IN_PROGRESS` step.
- A retry sends the same payload: the copy stored in the runner DB, never recomputed.
  Steps are independent; no step uses another step's output.
- The service keeps two tables. `payment_requests` holds the effects; its token column
  is **not** unique. `idempotency_keys` maps token -> saved request and response; the
  token is its primary key.
- The service inserts the payment request and the key row in **one transaction**, and
  commits before it sends the response.
- The dedup-disable flag skips `idempotency_keys` entirely; it does not change the schema.
- A step does not start until the previous step is `COMPLETED`.

Split engine:

- All money is integer cents. No floats anywhere in a calculation.
- Each receipt's shares add up to that receipt's total exactly, to the cent.
- After the computed payments, every person's balance is exactly zero.
- The same event always gives the same output, byte for byte (decision 11 depends on it).

App (phase 2):

- No splitting, rounding or settlement outside `split.py`; adding up whole-cent amounts
  `split.py` already produced is allowed. Amounts are integer cents end to end; the
  frontend only formats them.
- One Approve / Settle up submission creates at most one settle-up, however many times
  the request arrives (decision 51).
- An outing in a settle-up is locked (decision 52).
- Settle-up payments are sent only through `runner.py`, never directly from the app.

## Crash injection

- Controlled by `CRASH_AT` / `CRASH_ON_STEP` environment variables (decisions 25-28,
  33, 34).
- `os._exit(7)`, not an exception, so no cleanup runs. It must behave like a real kill.
- The required crash point sits between the HTTP response returning and the completion
  write.
- In the app, crash injection is available only when the app is started with a
  `--demo` flag, which passes the variables to the runner subprocess. Never on by
  default (decision 55).

## Testing requirements

- Phase 1 tests keep passing unchanged.
- Tests that involve a crash run the runner as a **subprocess** so the crash is a real
  process death.
- Main test: crash at window C, assert `IN_PROGRESS` and exactly 1 payment request;
  resume; assert `COMPLETED` and still exactly 1. Negative control: the same with
  `--no-dedup` gives 2.
- **Owner-written fixtures** are the source of truth for money. Engine tests check
  against them. For phase 2, the owner writes a hand-worked group fixture (two or more
  outings, different payers; `tests/fixtures/groups/group_two_outings.json`) with the
  expected balances and payments; the app must match it exactly.
- Entering `tests/fixtures/sushi_dinner.json` through the app API must give exactly its
  expected shares.
- A double-submitted Approve / Settle up creates one settle-up and one set of requests.
- Never change a fixture to make a test pass. A mismatch is reported to the owner.
- Every milestone ships with its tests. Run the full suite before proposing a commit.

## Design decisions

Status is `PROVISIONAL` until the owner confirms.

| # | Decision | Current choice | Status |
|---|---|---|---|
| 1 | Token generation | Random UUID, saved in the same transaction as `IN_PROGRESS` | APPROVED |
| 2 | Stack (core) | Standard library only (`http.server`, `urllib.request`, `sqlite3`, `argparse`) + `pytest` | APPROVED |
| 3 | Same token, different payload | Service rejects with 422. Bodies are compared as canonical JSON, stored as text | APPROVED |
| 4 | Milestone order (phase 1) | Service, runner, crash recovery with the negative control, split engine, inbox | APPROVED |
| 5 | Service schema | Two tables: `payment_requests` (effects) and `idempotency_keys` (unique token, saved request and response) | APPROVED |
| 6 | Counting effects in tests | Tests read the service's SQLite file directly. The only service `GET` route is the inbox page | APPROVED |
| 7 | Killing processes in tests | `proc.kill()`, so the tests also run on Windows | APPROVED |
| 8 | Replay visibility | Service prints one `REPLAY key=...` line when it returns a saved response | APPROVED |
| 9 | Run identity | One runner database file is one run. Startup prints "new run" or "resuming" and, on resume, which step and that it reuses the stored token | APPROVED |
| 10 | Service errors | On a failed call the step stays `IN_PROGRESS` and the runner exits; the next start retries with the same token. HTTP timeout 5 s. Exit codes: 0 finished, 3 retryable, 4 rejected | APPROVED |
| 11 | Payload source | A run's computed payment list is stored in the runner DB. On resume, the runner recomputes from the event file and refuses to start if the result differs | APPROVED |
| 12 | Step-to-step data | Steps are independent | APPROVED |
| 13 | Service endpoint | `POST /payment-requests` with `{"payer", "payee", "amount_cents"}`; response carries `request_id` and echoes the fields. `payer == payee` is rejected with 400 and does not consume the key | APPROVED |
| 14 | Event format | `{"receipts": [...]}` plus optional `"description"`; unknown keys rejected. Each receipt has a unique `id` and one `payer`. Itemized: `items` (`name`, `price_cents`, `shared_by`), `tax_cents`, `tip_cents`. Even: `total_cents`, `split_evenly_among`. Tax and tip are cents as printed. Discounts are negative items. Zero-cent items allowed | APPROVED |
| 15 | Tax and tip allocation | Proportional to each person's post-discount item subtotal on that receipt; a negative person subtotal is rejected | APPROVED |
| 16 | Rounding | Exact fractions summed across the whole event, rounded once by largest remainder, ties broken alphabetically by name | APPROVED |
| 17 | Settlement | Exact minimum number of payments; at most 10 people; greedy kept only as a test baseline | APPROVED |
| 18 | Run creation | The runner takes the event file and calls the engine itself | APPROVED |
| 19 | Payments file format | Superseded by 14 and 37 | APPROVED |
| 20 | More exit codes | 2 invalid input or arguments; 5 computed payments differ from the stored run; 6 service returned a different result | APPROVED |
| 21 | Empty payments list | Superseded by 36 | APPROVED |
| 22 | HTTP timeout | `--timeout`, default 5 s | APPROVED |
| 23 | Run DB schema | One `steps` table; a CHECK refuses a non-PENDING step without a token | APPROVED |
| 24 | Verifying a 200 | The response must carry `request_id` and echo the stored fields exactly (compared as JSON); else exit 6 and the step stays `IN_PROGRESS` | APPROVED |
| 25 | Crash point names | `before_intent` (A), `after_intent` (B), `after_effect` (C), `after_complete` (D) | APPROVED |
| 26 | Crash exit code | `os._exit(7)` | APPROVED |
| 27 | Crash step | `CRASH_ON_STEP=K`, 1-based, default 1; fires on resume too if still set | APPROVED |
| 28 | Bad crash settings | Unknown point or bad step: exit 2 before anything runs | APPROVED |
| 29 | Window C crash location | Immediately after `send()` returns | APPROVED |
| 30 | Flush before crash | stdout is flushed before `os._exit` | APPROVED |
| 31 | Negative control timing | Shipped in M4 | APPROVED |
| 32 | `--no-dedup` behaviour | Skips `idempotency_keys` entirely; prints a `dedup DISABLED` warning | APPROVED |
| 33 | Armed-crash notice | Startup prints `crash injection armed: ...` | APPROVED |
| 34 | `CRASH_ON_STEP` without `CRASH_AT` | Exit 2 | APPROVED |
| 35 | Choosing among minimum settlements | Sorted names, fixed search order; payments sorted by (payer, payee) | APPROVED |
| 36 | Event needing zero payments | Prints `nothing to send: everyone is already settled`, exits 0, creates no run | APPROVED |
| 37 | Runner input | `--event FILE` | APPROVED |
| 38 | Negative person subtotal | Invalid event, exit 2 | APPROVED |
| 39 | Receipt `id` | Required, unique within the event | APPROVED |
| 40 | Inbox sections | One section per payee with at least one request; plain HTML, 2 s refresh, read-only, names escaped | APPROVED |
| 41 | Inbox order | Sections by payee name; rows by request_id | APPROVED |
| 42 | Inbox duplicate mark | A request whose idempotency key appears more than once in `payment_requests` is marked `DUPLICATE` (only possible with `--no-dedup`). Display only; `demo.sh`'s listing uses the same rule. Was the payer->payee pair, which falsely marked a later settle-up asking the same person again | APPROVED |
| 43 | Inbox path | Exact `/inbox`; anything else is 404 | APPROVED |
| 44 | Threaded service | `ThreadingHTTPServer`; one SQLite connection per request, 5 s busy timeout; `BEGIN IMMEDIATE` keeps dedup correct | APPROVED |
| 45 | Demo port | `demo.sh` uses 8765 for both rounds, overridable, falling back to a free port | APPROVED |
| 46 | Web stack | Flask JSON API (`app.py`) + React with Vite in `frontend/`, plain CSS with `tokens.css`, fonts via `@fontsource`. Flask serves the built frontend; the built files in `frontend/dist` are committed so the app runs without Node; README documents the npm build | APPROVED |
| 47 | App storage | `app.db`, separate from runner and service databases. Each settle-up gets its own runner database file, recorded in `app.db` | APPROVED |
| 48 | Identity | "Viewing as" person picker, remembered in the browser; not authentication. Seeded demo accounts | APPROVED |
| 49 | Group balances | Recalculated across all of a group's unsettled outings whenever one is added or changed, so only the net is owed | APPROVED |
| 50 | Settle-up execution | Settle up writes one event file combining all unsettled outings' receipts (receipt ids prefixed by outing id) and starts `runner.py --event` on it as a subprocess. The engine nets everything and computes the fewest payments; the 10-person cap applies per group. The group hub's balances and preview come from the same combined event, so they are exactly what would be sent; rounding happens once across the group, so a group share can be 1 cent off the sum of the outings' own shares, and the hub says so | APPROVED |
| 51 | Submission safety | The frontend creates a key when the Approve screen opens and sends it with Approve (`client_key`). `settle_ups.client_key` is UNIQUE; the check and insert run under `BEGIN IMMEDIATE`. A repeat returns the existing settle-up (200) and starts no runner; the same key with a different body (canonical JSON) is 422 and changes nothing | APPROVED |
| 52 | Locking | An outing is locked when it is approved into a settle-up (not when sending finishes); it can be in at most one. SQLite triggers refuse any change to a locked outing's rows (outings, receipts, items, sharers), so a future edit path (S4) inherits the lock | APPROVED |
| 53 | Receipt-total check | The flow asks for the receipt's printed total and warns when items + tax + tip don't match it. It warns; it doesn't block. The API stores `printed_total_cents` (nullable) and returns `matches_printed` true/false/null | APPROVED |
| 54 | Settle-up status | The frontend polls `GET /api/settle-ups/<id>` (1 s while sending). Each payment's state is read from the settle-up's runner database: pending, sending (IN_PROGRESS, runner running), unconfirmed (IN_PROGRESS, runner stopped; shown in the failed style), delivered. The runner's exit code becomes one plain message. Resume restarts the runner on the same run database, with the event file rewritten from the copy in `app.db`; at most one runner per settle-up | APPROVED |
| 55 | Crash demo in the app | `python app.py --demo` shows a "crash on payment K" control on the Approve screen; the API accepts `crash_on_step` only in demo mode and passes `CRASH_AT=after_effect` and `CRASH_ON_STEP` to the first runner start only (never to Resume). Without `--demo` the app strips any `CRASH_*` variables from the runner's environment. Demo mode also shows the runner's log on the status page | APPROVED |
| 56 | Data folder | All app data lives in a git-ignored `data/` folder: `data/app.db` now; runner and service databases join it in W3 | APPROVED |
| 57 | App port | `python app.py` listens on 8000 (5000 is often taken by macOS AirPlay); `--port` overrides | APPROVED |
| 58 | Seeding | `app.db` is created and seeded on first start; `python app.py --reset` deletes and reseeds it. Seed: 12 people covering every fixture name, 3 groups (Sushi crew, Weekend trip, Pizza night), no outings | APPROVED |
| 59 | Saving an outing twice | The frontend sends a `client_key` with Save outing; `outings.client_key` is UNIQUE; a repeat returns the existing outing. The same key with a different body (compared as canonical JSON, including the group) is rejected with 422 and changes nothing, as in decision 3 | APPROVED |
| 60 | Dollar input | The frontend parses typed dollars to integer cents with string operations, no floats, in one helper tested with vitest. The API accepts integer cents only | APPROVED |
| 61 | Per-person breakdown | Share, paid and balance per person from `split.py`, plus the items each person shared (name, full price, "split N ways"). No per-item cent amounts are computed | APPROVED |
| 62 | Several receipts | The API takes any number of receipts per outing; the flow adds one receipt per pass through steps 2-4, with "Add another receipt" on review | APPROVED |
| 63 | Outing fields | Title required, date optional | APPROVED |
| 64 | Sample receipts | Read from `tests/fixtures/*.json` (`input` only), so the hand-checked fixtures stay the one source of truth. An import replaces every receipt in the draft, so step 2 offers it (a text button) only while no receipt in the draft has amounts (phone polish 2: receipt 2 used to offer it and would have wiped receipt 1) | APPROVED |
| 65 | Outing payments | Step 5's button is "Save outing"; outings never send. Review and outing detail show each person's share, paid and balance for the outing. Per-outing payments, if shown, are labeled "If this outing were settled on its own", because settle-up nets across all unsettled outings (decision 49) | APPROVED |
| 66 | Receipt total before sharers | `POST /api/receipt-total` takes one receipt's amounts (no sharers) and returns `computed_total_cents` from `split.receipt_total` and `matches_printed`. Step 3 uses it, since preview needs every item to have someone | APPROVED |
| 67 | Live totals with unassigned items | Step 4 calls preview only once every item has at least one person; until then it says how many items still need someone and highlights them, in the card and in the share strip above Back/Next (decision 142) | APPROVED |
| 68 | Add-outing step count | The flow is 5 steps ("Step N of 5"); it ends at Save outing, and sending belongs to settle-up | APPROVED |
| 69 | Per-outing payments in W1 | Not shown on review or outing detail; the W2 group hub shows the real settle-up preview | APPROVED |
| 70 | Balance wording before "Viewing as" | Names ("Drew owes $9.22", "Alex is owed $40.00"); switches to "you" in W2 | APPROVED |
| 71 | Draft on refresh | Superseded by 89 | APPROVED |
| 72 | Client key generation | `crypto.randomUUID()` when available; otherwise a v4 UUID built from `crypto.getRandomValues`, so Save works over plain http on a LAN IP (not a secure context). Tested with vitest | APPROVED |
| 73 | After Save | Outing detail shows a "Next: settle up with the group" card, disabled and labeled "coming soon" until W2/W3 | APPROVED |
| 74 | Target screen width | Laptop/desktop, where the demo runs. Phone width must stay usable; phone-specific polish is S8, after the demo. **Superseded by 138-141** (S-D did S8): laptop and phone both | APPROVED |
| 75 | Quick picks in step 4 | Each item (and an even split) has "Everyone" (selects every group member) and "Clear", in the item's header row to the right of its name, with the price under the name (phone polish 2) | APPROVED |
| 76 | Group fixtures | Live in `tests/fixtures/groups/`, since phase 1 tests and `/api/samples` read every `tests/fixtures/*.json` as one event | APPROVED |
| 77 | "Viewing as" behavior | First visit asks "Who are you?"; the choice is kept in `localStorage` (guarded; a failed read asks again) and changed from the top bar. Home lists only the viewer's groups; group hub URLs open for anyone. Balances say "you" for the viewer, names for others | APPROVED |
| 78 | Hub payment count | `GET /api/groups/<id>/balances` also returns `payments_if_settled_separately_count` (sum of each outing's own payment count), so the hub can say "6 payments instead of 8" | APPROVED |
| 79 | Approve what you saw | Approve sends the `outing_ids` the Approve screen showed; if the group's open outings differ, 409 "review again" and nothing is created | APPROVED |
| 80 | Service alongside the app | `python app.py` starts `service.py` as a subprocess (`data/service.db`, log `data/service.log`, port 8001, `--service-port`, a free port if taken) and stops it on exit. Flask's reloader is never used, so only one service starts. `--reset` also deletes the service database and all runs. Approve and Resume first check the service answers (`GET /inbox`, 1 s); if not, 503 and nothing is created or locked. If it dies mid-run the runner exits 3 and Resume retries with the same token | APPROVED |
| 81 | What "settled" means | An outing is open (in no settle-up: counted in balances), settling (in an unfinished settle-up: locked, out of balances) or settled (its settle-up completed). The hub shows an unfinished settle-up as its own card and "All square" only with no open outings and no unfinished settle-up | APPROVED |
| 82 | One settle-up per group at a time | A partial unique index allows one unfinished settle-up per group; another Approve gets 409. An interrupted settle-up blocks a new one until it is resumed to completion | APPROVED |
| 83 | Inbox links | The status page links to the service's own read-only `/inbox` page (new tab): the independent witness, grouped by payee (decision 40). No per-friend anchors (would change `service.py`) | APPROVED |
| 84 | Settle-up with zero payments | Allowed: the runner prints "nothing to send" and exits 0; the outings become settled | APPROVED |
| 85 | Completion repair | Completion normally comes from the runner's exit code (a waiter thread). Reading a settle-up also marks it completed if no runner is running and its run database holds exactly `payment_count` steps, all COMPLETED (zero-payment settle-ups: once no runner is running), so a missed exit code after an app restart is repaired | APPROVED |
| 86 | Demo preload | None. The browser demo enters the sushi and tacos outings live; the fallback is `--reset` and redo | APPROVED |
| 87 | After a settle-up | No "All square" once requests are sent: real payment happens outside the app. A group with no open outings and a completed settle-up says "Waiting on payments · N of M paid" until every request is marked paid, then "All square" (S-A, decisions 106-112). "All square" also stays for a zero balance among open outings and a zero-payment settle-up. The old wording ("Everyone's been asked" / "Waiting on payments: paying happens outside the app" on the hub and Home, `nothingOpenWords` and its test) was retired by S-A; `paymentsWords` replaces it. The status page's "Everyone's been asked!" headline after sending is unchanged Outing badges: "Sending requests", "Requests sent" | APPROVED |
| 88 | Settled outing wording | A settling or settled outing shows each person's share ("Blair's share: $28.53 · requested") and what they paid, not an owes/owed balance, since requests were netted across outings (decision 50). "requested" (or "sending") appears only beside people who were sent a request in that settle-up; the outing API returns `settle_up.requested_person_ids` from `split.split` on the stored event. Once marked paid, "requested" becomes "paid" (decision 112) | APPROVED |
| 89 | Draft on refresh | The add-outing draft, its step and its Save `client_key` are kept in `sessionStorage` (guarded), cleared after Save; opening the flow for a different group starts fresh. Keeping the key means a refresh after a lost Save response can't create a second outing | APPROVED |
| 90 | Service response delay | `service.py --delay-ms N` (default 0, off): sleeps after the commit and before the response, so a manual kill of the runner lands in window C. No change to dedup, schema, or responses | APPROVED |
| 91 | Client gone during the delay | With the delay on, the service checks after the wait whether the client closed its connection (a write to a closed peer usually succeeds silently, so the log would show a normal 200) and if so prints one line, "client gone before the response (request was recorded)", and sends nothing | APPROVED |
| 92 | `--demo-slow` | `python app.py --demo-slow` implies `--demo` and starts the service with `--delay-ms 2000` | APPROVED |
| 93 | Runner killed by a signal | A negative exit code shows as stopped with Resume and "Sending was stopped from outside (signal N)" | APPROVED |
| 94 | Celebration | When a settle-up the viewer is watching completes: "Everyone's been asked! 🎉" and a full-window canvas confetti burst (two bottom-corner cannons, 160 + 40 pieces, about 2.8 s, colors read from tokens, pointer-events none), hand-rolled with no dependency. Once per settle-up (a ref plus the celebrated ids in `sessionStorage`). Reduced motion: no particles, a single 200 ms scale-in of the heading. `jsdom` is a test-only devDependency for the component tests | APPROVED |
| 95 | Avatar colors | FNV-1a hash of the name, its top bits choosing one of the six existing avatar tokens (token values unchanged). The Sushi crew's seven people get five colors, with no pale blue | APPROVED |
| 96 | Seeded sample history (X1) | `--demo` / `--demo-slow` add a "Roommates" group (Kai, Lane, Morgan, Noor, Quinn; fake names) with 9 outings, Sep-Nov 2026, read from `tests/fixtures/groups/roommates_history.json`, so seed and tests can't drift. Skipped if a Roommates group exists; `--reset` wipes it; plain `python app.py` never adds it. Sushi crew and the base seed are unchanged | APPROVED |
| 97 | Seeded settle-ups | Outings 1-8 are in 3 completed settle-ups inserted directly into `app.db` with `settle_ups.seeded = 1` (column added to old databases on start), never through `runner.py` or the service, so `service.log` and the inbox show only live actions. Their status page shows each payment as "Sample, never sent", no inbox link, no confetti; the hub's past list says "sample". Outing 9 stays open | APPROVED |
| 98 | Payments saved by netting | `split.netting_counts(events)` returns (separate, netted) using `split()` as is: a count, no new algorithm. The hub's separate count (decision 78) and insights both use it, and a later "Show the math" can reuse it | APPROVED |
| 99 | Average tip base | Mean over itemized receipts with a tip of tip ÷ item subtotal **before discounts** (positive-price items), how restaurants tip: sushi is 2340 ÷ 11700 = 20.0%. Insight only; split shares are unchanged (tax and tip are still allocated on the post-discount subtotal, decision 15). A ratio, not money: exact Fraction, rounded half up to 0.1%. Even splits and untipped receipts are left out | APPROVED |
| 100 | Insights (`insights.py`) | A pure function: group data in (members, outings as split.py events, settle-ups), dict out; no Flask or database, so unit-tested directly. `GET /api/groups/<id>/insights`, read-only. Covers every outing (open, settling, settled). Spend = sum of each outing's own split.py shares. Attended = on an item or even split (paying alone doesn't count); fronted = paid a receipt in it | APPROVED |
| 101 | Awards | Card Down (fronted most outings), Always There (attended most), Big Appetite (highest average itemized share), Sharing Is Caring (on the most positive-price items with 2+ sharers; discounts and even splits don't count, so an evenly-splitting group never gets it), Netting Hero (a group award, no person: total saved ≥ 1). Only with ≥ 2 outings; an award whose best is 0 is left out; ties are co-winners, alphabetical; each has a one-line why built in Python. None about owing money | APPROVED |
| 102 | Big Appetite display | Ranked by the exact average (Fraction) of a person's split.py share of each itemized receipt they ate from; the why shows total and count ("$105.54 across 5 itemized receipts"), so no money is rounded outside split.py | APPROVED |
| 103 | Insights panel | The group hub's Insights tab (decision 105; was a collapsed card at the bottom); it fetches the first time the tab opens. Stat tiles (total spent, average tip, payments saved: "None yet" when nothing was saved), one column on a phone, filled with no border; each settle-up's saving (left out when there is only one settle-up, since the tile already says it); per-person spend ("came to N of M · paid for K": outings attended and fronted); and award cards with the emoji on a `--color-accent` badge (fill only). An empty state with no outings; "Awards appear after 2 outings" with one | APPROVED |
| 104 | Membership check on writes | The frontend sends the "Viewing as" person in an `X-Viewer-Id` header on every request. Every write on a group (save outing, invite, Approve, Resume; S4's edit and delete must use the same `require_member`) answers 403 "You're not in this group. Switch Viewing as to a member to make changes." to a non-member, and 403 "Pick who you are (Viewing as) first." with no or an unknown viewer; nothing is written. Creating a group needs a viewer who is one of its members (403 "Include yourself in the group."). Reads, preview and receipt-total stay open (decision 77). The hub, Approve and status pages hide Add outing, Settle up, Approve and Resume for non-members and show the note instead; add-outing step 1 lists only the viewer's groups. **A membership check, not authentication**: anyone can still pick anyone (X2 replaces it). Phase-2 test clients send Alex by default | APPROVED |
| 105 | Group hub tabs | A header above the tabs: group name, member avatars, the viewer's balance line ("You owe $19.00 · 1 open outing") with the payment count ("6 payments settle everything (instead of 8)"), and Settle up for members (the not-a-member note otherwise); an unfinished settle-up's card sits under it. Tabs: **Outings** (default: Add an outing, open outings, the who-pays-whom preview and everyone's balance, then settled outings), **History** (past settle-ups, "sample" included), **Insights**, **Activity** (S-D, decision 136; added last, so End and arrow wrapping now land on Activity: the owner approved updating `hubTabs.test.js`'s four assertions for it, and `hubPanels.test.js` covers the fourth panel). The tab is in the URL query (`?tab=history`, `?tab=insights`, `?tab=activity`; none for Outings), each click pushes history so back/forward and refresh keep it; an unknown value means Outings. ARIA tabs with a roving tabIndex and ←/→/Home/End. A tab mounts on first visit and stays mounted (hidden), so Insights fetches once | APPROVED |
| 106 | Mark as paid: storage (S-A) | A STRICT `payment_marks` table in `app.db`, keyed by (settle_up_id, position): a payment is one runner step. Current state only (`marked_by`, `marked_at`); unmarking deletes the row. `CREATE TABLE IF NOT EXISTS`, so an older app.db gains it on start; `--reset` wipes it. Nothing in the runner, service or split engine changes, and no balance changes: settled outings are already out of balances (decision 81) | APPROVED |
| 107 | Mark as paid: idempotency | `PUT` / `DELETE /api/settle-ups/<id>/payments/<position>/paid`: the URL names the end state, so a repeat lands in the same state (200) with no client_key. A repeated mark keeps the first marker and time (`ON CONFLICT DO NOTHING`); the primary key allows one row per payment. Checks and write run under `BEGIN IMMEDIATE`; any refusal writes nothing. Both return the settle-up view | APPROVED |
| 108 | Who can mark | `require_member` (decision 104), then only the payment's payer or payee (403 "Only Drew or Alex can mark this payment."); either side can undo. Only delivered requests (runner step COMPLETED; pending, sending and unconfirmed are 409 "Only delivered requests can be marked paid."; a delivered step can be marked while later steps are still unfinished); seeded samples are 409 "Sample settle-ups can't be marked paid." | APPROVED |
| 109 | What "All square" counts | No open outings, no unfinished settle-up, and every request of every completed, non-seeded settle-up in the group marked paid. Seeded samples are left out of "N of M" (they can't be marked). The hub's balances API returns `requests_sent_count`, `paid_count`, `unpaid_payments`; Home returns the counts | APPROVED |
| 110 | Group-wide count | "4 of 6 paid" counts across all the group's live settle-ups | APPROVED |
| 111 | Unpaid requests with open outings | The hub header also shows "Waiting on payments · N of M paid" under the balance line while open outings exist, so older unpaid requests aren't hidden. Mark paid buttons are on the status page rows and the hub's nothing-open card | APPROVED |
| 112 | Paid outing wording; confetti | A settled outing's person badge is "paid" once all their requests in that settle-up are marked (`settle_up.paid_person_ids`); the heading is "Everyone's paid" when the settle-up is fully paid (`settle_up.all_paid`). The hub fires decision 94's confetti once when a mark it saw turns the group all square (remembered as `paid:<newest settle-up id>`) | APPROVED |
| 113 | Scanner backends (X3) | Pluggable: `name` and `scan(image) -> reply`. `vision` (Apple Vision via `ocrmac` plus our rule-based parser; free, local, no key) is the default; any other only when named in `RECEIPT_SCANNER`, so an API key alone never sends a photo out. No silent fallback; an unknown name stops startup. The button is hidden only when no scanner can run. `GET /api/scan` says which (`/api/config` is pinned by a test) | APPROVED |
| 114 | Scanners copy, Python computes | A reply is `{merchant, lines: [{kind, name, amount}]}` with amounts as printed text. `scan.check_reply` turns text into cents and does every sum; no scanner or model does arithmetic. Owner fixtures: `tests/fixtures/scans/checks/` | APPROVED |
| 115 | Scan flags | `total_mismatch`, `subtotal_mismatch`, `missing_total`, `multiple_totals`, `item_after_summary` (decision 122), `bad_amount`, `negative_amount` warn; they never block or correct. An unreadable amount is left blank and turns the mismatch checks off. "Discount Total" lines are left out of the subtotal check | APPROVED |
| 116 | Service charges and fees | "Large Party", "Service Charge" and "Gratuity" are tip, added to any Tip line; other fees become an item | APPROVED |
| 117 | Several totals | The last one is used, and it is flagged | APPROVED |
| 118 | Photos | In memory only: the raw request body, 10 MB limit, never written to disk or logged. A scan needs a viewer and writes nothing to `app.db` | APPROVED |
| 119 | Scan accuracy | Hand-labeled receipts marked `dev` (may be tuned on) or `test` (only measured), reported as counts per field, including "silently wrong" (wrong money, no flag). Real receipts stay in the git-ignored `scan_private/` | APPROVED |
| 120 | OCR pairing (tilted photos) | From the first subtotal-type label down, summary labels and amounts are paired in order if the counts match. Above it, quantity lines (`^\d+\s+[A-Za-z]`, only near or below the first price, so addresses don't count) and prices likewise. Otherwise rows are matched; an amount-only row belongs to the unpriced label just above. Lone numbers and unpriced lines never become items | APPROVED |
| 121 | Clearly tilted photos; unsure names | Before parsing, text boxes are straightened when they clearly tilt: the amount from how box height grows with width (slope ≥ 0.1, and at least 3 amounts), the direction from the price column's lean. Milder tilt is left to decision 120. **The 0.1 cutoff is based on one receipt (lone_star_noodle); re-check it when more tilted receipts are added.** A merchant name OCR was unsure of is used only when no confident line is above the address | APPROVED |
| 122 | Misread summary lines | A one-word label of at most 6 characters, one edit (letter changed, added or dropped) from tip, tax or total, is that kind ("IiP" is tip), but only in the summary region: at or after the first subtotal-type line, or, with no subtotal, below the last quantity line. Among the items a one-word item like "Tap" stays an item. Flag `item_after_summary` (with the line number of the first one) when an `item` line comes after the first subtotal, tax, tip or total line; discounts and fees below the subtotal are normal and don't count. Either one alone catches the re-saved lone_star scan (`checks/lone_star_iip.json`) | APPROVED |
| 123 | Edit an open outing (S-C) | `PUT /api/outings/<id>` takes the create body plus `base_revision`; members only (`require_member`). Same id, group and original Save `client_key`/`client_body`; title, date and every receipt replaced in one `BEGIN IMMEDIATE` transaction. Locked is 409 "This outing is part of a settle-up and can't be changed."; decision 52's triggers refuse it too (a trigger abort is mapped to the same 409). `GET /api/outings/<id>/edit` returns the body PUT takes, the revision and `locked`; the flow loads it like a sample, opens on review, and says "Save changes". The group can't change. The outing views are unchanged (existing tests pin them) | APPROVED |
| 124 | Outing revisions | `outings.revision` (default 1, added on start to old databases), +1 per edit. A stale `base_revision` is 409 "Someone changed this outing. Review again." and writes nothing, unless the stored outing already equals the body (canonical JSON, sharer order ignored): then 200, no change, so a double-click or retry is harmless. The edit draft is kept in `sessionStorage` with `editing: {outingId, revision}` and is picked up only for that outing at that revision | APPROVED |
| 125 | Approve checks revisions | The balances API returns `open_outing_revisions` ({id: revision}) with the preview; Approve sends it as optional `outing_revisions` (the frontend always does). Any mismatch is decision 79's 409 "Review again" and nothing is created or locked. Optional so phase-2 tests pass unchanged | APPROVED |
| 126 | Soft delete | `outings.deleted_at` (nullable). `DELETE /api/outings/<id>` sets it; a repeat is 200, same state. Members only; locked is 409 (the outings UPDATE trigger refuses it too). A deleted outing leaves every list, balance, insight and count; reading or editing it is 404. A retried original Save with its `client_key` is 409 "This outing was deleted." and creates nothing. The detail page asks first, then the hub shows "Deleted <title>" | APPROVED |
| 127 | Saved splits | Named sets of a group's members (`saved_splits` + `saved_split_members`, STRICT, `UNIQUE (group_id, name)`). Chips on a row under each item's people chips in step 4 (only when the group has saved splits); a tap selects exactly those people. "Save these people (Bob, Cam)" appears once, under the items, for the selection changed last, when it's 2+ people that aren't everyone or an existing set (phone polish 2; was inside every item); a "Saved splits" card lists them with Remove. Selection only, no money | APPROVED |
| 128 | Saved split API | `GET/POST /api/groups/<id>/saved-splits`, `DELETE /api/saved-splits/<id>?group_id=`. Writes are members only; people must be members; 2+ people; name 1-40 characters. Same name and people again is 200 with the existing one; same name, other people is 409 "A saved split with this name already exists". A repeated DELETE is 200 (the query's group lets it check membership); another group's id is 404 | APPROVED |
| 129 | Summary text in Python | `summary.py`: pure functions, names and cents in, text out; no money math (only sums of whole cents already produced) and `insights.dollars` for `$1,234.56`. Owner-checked texts in `tests/fixtures/groups/group_two_outings_summary.json`. The browser only copies | APPROVED |
| 130 | Where the summary is | Group hub header while outings are open (`GET /api/groups/<id>/summary`: open outings with totals and payers, then the settle-up preview, the same combined event as decision 50) and the settle-up status page (`GET /api/settle-ups/<id>/summary`: each request from the runner's database, "(paid)" marks, "N of M paid", "Still waiting on $X"). Read-only. Seeded samples: hidden, and the API answers 409 | APPROVED |
| 131 | Copying | `navigator.clipboard.writeText` in a secure context; otherwise (or if refused) a hidden textarea and `document.execCommand("copy")`, so it works over plain http on a LAN IP (like decision 72). Success: toast "Copied! Paste it in your group chat."; failure: the text in a read-only box to copy by hand. Tested with vitest | APPROVED |
| 132 | Activity storage (S-D) | A STRICT, append-only `activity` table in `app.db` (triggers refuse UPDATE and DELETE). Each entry is written in the same `BEGIN IMMEDIATE` transaction as the change it describes, so both commit or neither does. Facts are copied as they were (title at the time, the old title on a rename, the amount the runner sent, the request count), so a later rename doesn't rewrite history. `CREATE TABLE IF NOT EXISTS`; `--reset` wipes it; no backfill (earlier actions have no actor) | APPROVED |
| 133 | What is an entry | Text from `activity.py` (pure, names not "you", `insights.dollars`): "Casey added Sushi night"; "Alex edited Tacos" / "Alex edited Tacos (now Late-night tacos)"; "Blair deleted Coffee"; "Alex settled up (6 requests)" / "(1 request)" / "(no requests needed)"; "Drew marked $21.22 to Alex as paid" (payer) / "Alex marked $21.22 from Drew as paid" (payee; "as" added in phone polish 2); "Drew unmarked $21.22 to Alex"; "Alex added Harper to the group". Not entries: group creation, saved splits, scans, Resume and runner finishing, anything refused | APPROVED |
| 134 | Repeats | An entry only when state changed: Save on 201 only, an edit only when `replace_outing` runs, a delete only if not already deleted, Approve only when the settle-up is inserted, mark/unmark only when a row was inserted/deleted, invite only for new members. Real back-and-forth (mark, unmark, mark) is three entries; no collapsing | APPROVED |
| 135 | Activity API | `GET /api/groups/<id>/activity`, read-only, open like other reads, 404 unknown group; newest first by id, all entries: `{id, kind, text, actor, created_at, seeded, outing_id (null once deleted), settle_up_id}` | APPROVED |
| 136 | Activity tab | The hub's fourth tab, after Insights (`?tab=activity`). Fetches again each time it's selected. Row: actor avatar (a 🤝 spot when there's no actor), text; a row with an outing or settle-up to open is one tap target (the link covers the row, no underline, a "›" at the end), a row with nowhere to go has none of that; the time on a small line under the text ("Today", "Yesterday", else the date, in local time), a "sample" pill for seeded rows; empty, loading and error states | APPROVED |
| 137 | Seeded Roommates feed | `seed_demo_history` adds `seeded = 1` entries in date order: each outing "added" by the payer of its first receipt, at its `created_at`; each settle-up "Settled up (N requests)" with no actor. 12 entries | APPROVED |
| 138 | Phone check | `npm run check:phone` (`frontend/scripts/phone-check.mjs`): `playwright-core` (test-only devDependency) drives the installed Google Chrome, no browser download. It starts its own `app.py --demo` on 8100/8101 with a throwaway data folder, walks every page at 375x812 (touch) and 1280x800, and fails on horizontal scroll, anything cut off past the right edge (outside a box meant to scroll), a tab bar that doesn't fit, a tap target under 44x44 (links inside a sentence excepted), Approve/Resume not pinned on a phone, or the wrong scan buttons. Phone polish 2 adds: a `:hover` rule outside `@media (hover: hover)` (decision 143), a step-4 chip whose width changes when tapped, Everyone not on its item's header row, a share strip outside the pinned bar or not its two 44px rows (and a "…" under 44x44), or shown at all at 1280, stat tiles in more than one column on a phone, and an Activity row with one line of text taller than 64px. Screenshots in git-ignored `data/screenshots/`. Not in `npm test` (needs Chrome and Python) | APPROVED |
| 139 | Tap targets and fit | 44px minimum, as DESIGN.md sets for buttons: the header logo, back links, whole-row lines (were 40px), and links that are a line's main text (`.tap-link`: "Casey pays you", inbox links); a link that covers its whole row (`.row-link`, Activity lines since phone polish 2) is measured by its row; the demo crash chips 44px wide. Under 480px the four hub tabs share the width with 8px padding (they needed 380px of 343px) | APPROVED |
| 140 | One-handed | Approve and Resume sit in `StepFooter`, the add-outing flow's bar: pinned to the bottom below 720px, inline above. Under 480px Mark paid fills the rest of its row; Undo stays a small text button | APPROVED |
| 141 | Camera on a phone | On a touch screen (`matchMedia("(pointer: coarse)")`, guarded), Scan receipt is two buttons: **Take a photo** (`capture="environment"`, the rear camera) and **Choose a photo** (no `capture`: the library or files). A laptop keeps one Scan receipt. The note under them says "Read by the app on your computer, not sent anywhere else. The photo isn't saved." on a touch screen; a laptop keeps "Read on this Mac. The photo isn't saved." (phone polish 2). Scanning still runs on the Mac; the phone reaches it with `--host 0.0.0.0`. Photos are still never saved (decision 118) | APPROVED |
| 142 | Share strip (phone polish 2) | Step 4's StepFooter shows each person's share from the preview API (the same debounced request as the card): a 24px avatar plus the amount, the name for screen readers. The avatar shows the initial, or two letters when members share one: the initial plus the letter at the first position where the name differs from every other member with that initial (Blair "Bl" / Bob "Bo", Cam "Cm" / Casey "Cs"; none: the first two letters). The strip is exactly two 44px rows, reserved in the page's bottom padding from the first render; past what fits (about 8 at 375px), a 44px "…" scrolls to the full "Each person's share so far" card, which stays below. Before every item has someone it shows decision 67's count. Phone only: hidden at 720px and up, where Back/Next sit inline right under the full card | APPROVED |
| 143 | Hover only where it can hover | Every `:hover` style is inside `@media (hover: hover)`, so a tap on a phone leaves nothing tinted (iOS keeps `:hover` on the last thing tapped). Phone-check fails on any `:hover` rule outside it | APPROVED |

## Milestones

### Phase 1: core (complete)

M1 mock service, M2 service pivot, M3 runner happy path, M4 crash injection and
negative control, M5 split engine, M6 inbox page, M7 scripted demo and README. All
complete on `main`. The pre-pivot state is tagged `pivot-bill-split`; the first commit
is tagged `start`.

### Phase 2: web app core (complete)

Each milestone: plan, owner approval, build, tests, commit, notes commit.

| # | Milestone | Done when |
|---|---|---|
| W1 | **App skeleton and add-outing flow, through review.** Flask API, `app.db`, seeded demo accounts, groups and memberships, outings with itemized and even-split receipts, the guided flow steps 1-5 (no sending), outing detail. Design tokens in place | The sushi fixture entered through the API gives exactly its expected shares; the flow works at laptop width and stays usable on a phone |
| W2 | **Home, group hub and running balances.** "Viewing as" picker, home page with each group's net balance, group hub with members' balances across unsettled outings and the fewest-payments preview | The owner's hand-worked two-outing group fixture gives exactly the expected balances and payments |
| W3 | **Approve, settle up, live status, resume, submission safety.** Settle-up runs `runner.py` against the mock service; status page; Resume; locking; `--demo` crash control | Crash mid-send, resume, and each friend gets exactly one request; a double-submitted Approve creates one settle-up; existing crash tests still pass |
| W4 | **Polish and handoff.** Empty, loading and error states; animations and "All square" moment from `DESIGN.md`; README, `DEMO.md` (browser demo), the engineering log (`docs/engineering-log.md`, was NOTES.md); merge `web-app` into `main` | Fresh clone runs the app and tests from the README; the owner clicks through every page; merged |

### Phase 3: stretch goals (after the core is merged)

One at a time, each with its own plan and approval.

| # | Feature | New logic to test |
|---|---|---|
| S1 | Mark as paid (built as S-A, decisions 106-112; it changes no balance, since settled outings are already out of balances) | `group_two_outings_paid.json`: 4 of 6 paid, then All square |
| S3 | Option to charge gratuity on pre-discount prices. **Dropped** (would change `split.py`'s allocation, decision 15) | — |
| S4 | Edit and delete outings before settle-up, with clear locking after (built in S-C, decisions 123-126) | Editing a locked outing is refused |
| S5 | Activity feed per group (built in S-D, decisions 132-137) | Entry order and content (`group_activity.json`) |
| S6 | Copy-to-group-chat summary (built in S-C, decisions 129-131) | Text matches the split |
| S7 | Saved default splits (built in S-C as named people sets, decisions 127, 128) | Applying a saved split |
| S8 | Phone polish: every screen checked and tuned at 375px (item rows, long names, pinned Back/Next, touch targets), per `DESIGN.md`'s mobile-first rules (built in S-D, decisions 138-141) | Screenshot walk-through at 375px with no horizontal scroll or clipped text (`npm run check:phone`) |

### Phase 4: extra stretch

| # | Feature | Catches |
|---|---|---|
| X1 | Group insights and awards on the group hub, with seeded Roommates history (decisions 96-103) | Every metric computed in Python and tested against hand-worked numbers (`group_two_outings`, `roommates_history`) |
| X2 | Firebase login replacing "Viewing as" | No credentials in the repo; Firebase Auth emulator for local runs; Flask must verify ID tokens on every request; keep "Viewing as" as demo mode when Firebase isn't configured |
| X3 | Receipt scanning | Needs OCR or a model; recorded replies so tests run offline; labeled receipts and a baseline to compare against |

Current milestone: **none. P2 README for a stranger (rewritten README with screenshots from `npm run screenshots`, a Mermaid diagram and claims linked to tests; DEMO.md truth fixes) is done on `portfolio/p2-readme`, awaiting the owner's review.**

Roadmap and per-milestone rules: docs/process/roadmap.md.

## Known limitations (document, do not fix)

- From a phone (`--host 0.0.0.0`), the status page's inbox links don't open: the
  service listens only on `127.0.0.1` and `inbox_url` names that address. Fixing it
  would change how `service.py` listens (rule 10: ask first).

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
- If the app process is hard-killed while a runner is sending, the runner child keeps
  going for a moment. After restarting the app, wait a few seconds before Resume (two
  runners on one run database is the "one runner per database" limit above).
