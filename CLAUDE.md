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

Milestones are built by a **builder** session and audited by a **project-manager (PM)**
session. The owner delegated plan approval and design decisions to the PM (2026-12-19).
Numbered decisions live in [docs/decisions.md](docs/decisions.md); "decision N" anywhere
refers to row N there. Known limitations: [docs/limitations.md](docs/limitations.md).
Roadmap, per-milestone rules and the phase 1-4 history:
[docs/process/roadmap.md](docs/process/roadmap.md).

1. **One milestone at a time.** Implement only the current milestone. When it is done,
   stop, explain what was built and why, and report to the PM before starting the next.
2. **Plan before code.** Before planning, grep `docs/decisions.md` for the area being
   changed. Propose files, data model, API endpoints, pages and tests first; the PM
   approves the plan. A PM brief that sets a milestone's scope counts as that approval:
   the builder plans within it, builds, and reports the plan with the work. Every plan
   and report lists the decision numbers it relies on or changes.
3. **Recording decisions.** A design decision not already in `docs/decisions.md` is
   appended there with the next number and status `AGENT-DECIDED`; the owner reviews
   these later and may overturn them. Existing `APPROVED` rows stay `APPROVED`. Present
   the options and the choice in the plan or report; never decide silently. Decisions
   marked `PROVISIONAL` must be confirmed in the plan of the first milestone that
   depends on them.
4. **Commit at every checkpoint.** A checkpoint is any finished, working chunk: a
   milestone, an approved round of changes, a fix, a docs update. One commit per
   checkpoint, with all tests passing. Do not commit unapproved work.
5. **Keep it small.** The simplest code that is correct. No features beyond the current
   milestone.
6. **Update the docs** when a decision is made or changed (`docs/decisions.md`), and
   update the "Current milestone" line at the end of this file.
7. **Keep docs/engineering-log.md.** After each milestone commit, append a dated entry:
   what was built, decisions made or overridden, any bug and how its cause was found,
   and the milestone's commit hash. A commit can't contain its own hash, so commit the
   entry right after the milestone as a follow-up commit, `Notes: <milestone>`.
8. **Branch.** See Branch rule.
9. **Design.** All UI follows `DESIGN.md` and uses only the variables in
   `frontend/src/tokens.css`. No new colors, fonts, shadows or radii without asking.
   Every page needs its empty, loading and error states. Every page works at laptop
   width (1280px) and on a phone (375px): no horizontal scroll, nothing cut off, tap
   targets at least 44x44, the main action within thumb reach (decisions 138-141).
   Run `npm run check:phone` in `frontend/` before a commit that changes the UI.
10. **Protect the core.** Do not change the behavior of `split.py`, `runner.py` or
    `service.py` without asking first. Their existing tests must keep passing
    unchanged. The app calls them; it does not reimplement them.
11. **Stop and report to the owner instead of proceeding** for: any behavior change to
    `split.py`, `runner.py` or `service.py`; anything needing the owner's accounts or
    money (hosting, a real Firebase project, paid APIs); rewriting git history; merging
    into main; changing an owner-written fixture.
12. **New money logic.** Expected values are worked out independently of the code
    before it is written, and flagged for the owner's review.

## Out of scope: do not implement

- Custom binary WAL or any hand-rolled log format
- Concurrency in the runner: it stays strictly sequential, one step at a time, in
  order. The mock service is multi-threaded (decision 44) and the app server may serve
  requests concurrently, but only one settle-up runs per group at a time
- CRC or checksum-based corruption recovery
- Rust; non-Python backend code (the frontend is React, decision 46)
- Multiple runners sharing one database
- Real payments, real payment providers, or real notifications (SMS, email, push)
- Real accounts, login or authentication outside X2 (now in scope: X2 part 1 did the
  server side, decisions 161-169; part 2, the browser sign-in, is next)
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
Work on portfolio/*, stretch/* or docs/* branches. The builder commits but never
pushes. The PM pushes and opens the PR after its audit. Only the owner merges, with
merge commits. Never commit to main. The graded version stays at tag final-submission
(7ef01fc).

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

Current milestone: **X2 part 1, accounts on the server (portfolio/x2-auth-backend, stacked on P4), done, awaiting PM audit; X2 part 2 (browser sign-in) is next.**
