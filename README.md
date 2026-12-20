# Tabby

**[Run it locally](#quick-start)** · **[Run the crash-safety showcase in Docker](#run-the-live-demo-with-docker)**

[![CI](https://github.com/aditisrivastava0805/tabby/actions/workflows/ci.yml/badge.svg)](https://github.com/aditisrivastava0805/tabby/actions/workflows/ci.yml)

**A bill splitter built like payment infrastructure: kill the sender at any instant and
every friend still gets exactly one payment request.**

Tabby splits a group's bills to the cent. Underneath is a fault-tolerant core: a sender
that writes its intent to disk before every request, a payment service that deduplicates
by idempotency key, and a test harness that kills the sender, as a real process death,
at every point of every payment to prove nothing is lost or sent twice. A Flask + React
app sits on top. Mock payments only: nothing real is charged or sent.

![The Sushi crew group hub: Alex is owed $110.88 across 2 open outings, and 6 payments settle everything instead of 8](docs/images/hub.png)

### Fault tolerance, proven by killing processes

- **Exactly-once payment requests across crashes.** Every request carries an idempotency
  key that the sender saves *before* sending and reuses on every retry; the service
  deduplicates by that key. That's at-least-once delivery plus dedup, and neither side
  manages it alone. The main test kills the sender in the worst window, after the
  service recorded the request but before the sender wrote that down, then resumes it:
  still one request. A negative control runs the same crash with dedup off and shows the
  duplicate appear.
- **A crash grid with planted bugs.** [`crash_grid.py`](#crash-grid) crashes the sender
  at each of the 4 crash windows on each of 6 payments (24 process deaths), resumes
  every one and checks the service's database: the guarantee holds in 24/24. Then it
  reruns the grid against 6 deliberately broken copies of the core, and every bug is
  caught. The three classic duplicate bugs show up only in that worst window, which is
  why a test that crashes anywhere else proves very little.
- **Recovery is the normal code path.** There is no separate recovery system: a
  restarted sender finds the interrupted step and retries it with its stored key. The
  product server also finishes unfinished settle-ups by itself at every start, and its
  nightly backup is taken with everything stopped, so restoring one can't duplicate a
  request.
- **The same guarantee one layer up.** A double-clicked, refreshed or retried
  **Approve** creates one settle-up, even with five arriving at once, and nobody is
  asked twice.
- **All of it in CI.** Every push runs the crash tests as real subprocesses, the full
  crash grid, the Python and frontend suites, phone-layout checks, an end-to-end
  sign-in walk and a build of the Docker image in both modes.

### Exact money

Integer cents and exact fractions, rounded once, so every cent is accounted for and
everyone ends at exactly zero, settled with the fewest possible payments. Checked
against hand-worked fixtures.

[Quick start](#quick-start) · [How exactly-once works](#how-exactly-once-works) ·
[The money](#the-money) · [Walkthrough (DEMO.md)](DEMO.md)

## See it work

Friends add an outing, see what everyone owes across outings, and settle up. Here the
sender is made to crash on payment 3 of 6, right after the service recorded it, then
resumed. These screenshots are made by `npm run screenshots` (in `frontend/`) from a
fresh `--demo` app.

| | |
|---|---|
| ![Step 4 of adding an outing: tap who had each item on the sushi receipt](docs/images/add-outing.png) | ![The Approve screen: 6 payments, with the demo crash set to payment 3](docs/images/approve-crash.png) |
| **1. Add an outing.** Type the receipt or import a sample, check it against the printed total, then tap who had what. | **2. Approve.** 6 payments cover both outings. In demo mode you can choose a payment to crash on. |
| ![Sending stopped: 2 of 6 delivered, Drew's request not confirmed, Resume](docs/images/status-interrupted.png) | ![Everyone's been asked: 6 of 6 requests delivered](docs/images/status-done.png) |
| **3. Crash.** The service recorded Drew's request, but the sender died before writing that down: "Not confirmed". | **4. Resume.** The retry reuses Drew's key, the service replays its saved answer, and all 6 are delivered. |
| ![The payment service's inbox: Dedup ON, 6 payment requests, Alex received 6 requests](docs/images/inbox.png) | |
| **5. The independent witness.** The service's own read-only inbox: 6 requests, one per person, none marked DUPLICATE. | |

On a phone (375 px), the main action stays under your thumb:

<p>
  <img src="docs/images/phone-hub.png" width="250" alt="The group hub on a phone">
  <img src="docs/images/phone-interrupted.png" width="250" alt="The interrupted settle-up on a phone, with Resume pinned to the bottom">
</p>

## Quick start

You need Python 3.12 or newer (tested on 3.12 and 3.14). Node is **not** needed to run
the app: the built frontend (`frontend/dist`) is committed.

```
git clone https://github.com/aditisrivastava0805/tabby.git
cd tabby
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python app.py
```

Then open **http://127.0.0.1:8000**. That one command runs the Flask app on port 8000
and the mock payment service (`service.py`) as a subprocess on port 8001; Ctrl-C stops
both. The service listens only on `127.0.0.1`; its read-only inbox page is passed
through the app at **http://127.0.0.1:8000/inbox**, so it opens from a phone too. Use whichever `python3.x` you have (3.12 or newer). On macOS, a plain `python3`
may be the system's 3.9.

Pick who you are (**Viewing as**: a demo picker for the seeded people, not a login),
open a group, add an outing and settle up. [DEMO.md](DEMO.md) is a 20-minute,
click-by-click tour where every number can be checked against a fixture.

| Option | What it does |
|---|---|
| `--demo` | Adds "crash on payment K" to the Approve screen, shows the sender's log on the status page, and adds a seeded **Roommates** group with three months of sample history |
| `--demo-slow` | `--demo`, plus the service waits 2 s after recording each request before answering, so `pkill -9 -f runner.py` mid-send is a real kill in the worst window |
| `--reset` | Deletes all app data, the service's inbox and every run, then reseeds |
| `--port N` / `--service-port N` | App port (default 8000) / service port (default 8001; a free port if taken, printed at startup) |
| `--host 0.0.0.0` | Listen on your network, to open the app from a phone |
| `--public-demo` | `--demo` for strangers: a "data resets every night" banner, no receipt scanning, a 256 KB request limit, served by `waitress` instead of Flask's development server. The Docker image runs it (below) |

Crash injection is off unless you pass `--demo`: without it, the app removes any
`CRASH_AT` / `CRASH_ON_STEP` variables from the sender's environment.

Everything the app stores lives in `data/` (git-ignored):

| File | What it is |
|---|---|
| `data/app.db` | Groups, people, outings, receipts, settle-ups |
| `data/service.db` | The mock service's payment requests and idempotency keys |
| `data/service.log` | The service's output, including its `REPLAY key=...` lines |
| `data/runs/` | One sender database, event file and log per settle-up |

## Two modes

One image, one codebase, two ways to run it, chosen by `TABBY_MODE`:

| | `product` (the default) | `showcase` |
|---|---|---|
| Who it's for | Friends who really split bills | A visitor who wants to see crash-safety |
| Sign-in | Real accounts (Firebase) | None: "Viewing as" picker |
| Data | Kept on a volume, backed up nightly | Seeded sample data, reset every night |
| Demo features | Off: no crash chips, no runner log, no banner, no mock inbox | On: crash chips, runner log, the banner, the inbox at `/inbox` |
| Unfinished settle-ups | Resumed automatically at every start | Resume button |
| Where a friend sees a request | **Requests** in the top bar | The mock inbox |
| Receipt scanning | Off (macOS only) | Off |

Tabby isn't hosted anywhere: both modes run on your own machine. The showcase needs
only Docker. Product mode in the container needs a real Firebase project, because the
container listens on every address and the Auth emulator is refused there (decision
174). To try product mode with no Firebase project, run it from source against the
Auth emulator: see [Accounts](#accounts-optional).

```
docker build -t tabby .

docker run -d -p 8000:8000 -v tabby-data:/app/data \
  -e FIREBASE_PROJECT_ID=... -e FIREBASE_API_KEY=... -e FIREBASE_AUTH_DOMAIN=... tabby

docker run --rm -p 8000:8000 -e TABBY_MODE=showcase tabby
```

Product settings: the three `FIREBASE_*` variables (see [Accounts](#accounts-optional)),
and optionally `BACKUP_HOUR_UTC` (10), `BACKUP_EVERY_SECONDS` and `BACKUP_KEEP` (7).
Showcase settings: `RESET_HOUR_UTC` and `RESET_EVERY_SECONDS`. Both take `PORT`. Backups
and restoring: [docs/operations.md](docs/operations.md).

How each way of starting it maps to the code:

| Command | What it is |
|---|---|
| `python app.py` | Viewing as, local dev |
| `python app.py --demo` / `--demo-slow` | Viewing as plus the crash control (slow: lets you kill the sender by hand) |
| `python app.py --public-demo` | The showcase's app: banner, no scanning, waitress |
| `FIREBASE_PROJECT_ID=... python app.py` | Accounts mode for local dev (the Auth emulator works) |
| `python app.py --product` | The product server: accounts required, no demo features, auto-resume |
| `TABBY_MODE=showcase` (container) | `serve.py` runs `live_demo.py`, which runs `app.py --public-demo --reset` |
| `TABBY_MODE=product` (container) | `serve.py` runs `app.py --product`, with the nightly backup |

## Run the live demo with Docker

One image holds the app and the mock payment service, with the seeded demo data:

```
docker build -t tabby .
docker run --rm -p 8000:8000 -e TABBY_MODE=showcase tabby
```

Open **http://localhost:8000**. A banner says it's a demo: data resets every night and
payments are mock. Receipt scanning is hidden (it needs macOS); the "crash on payment
K" control on the Approve screen is there, since it's the point of the demo. The inbox
is at **/inbox**, through the app.

With `TABBY_MODE=showcase`, [serve.py](serve.py) runs [live_demo.py](live_demo.py), a small supervisor: it starts
`app.py --public-demo --reset`, and every night at 10:00 UTC (2 AM Pacific) it stops the app cleanly
(the app stops the service; it waits until no sender is left) and starts it again with
`--reset`. Every start of the container is a fresh demo too. Settings, all optional:

| Variable | Default | What it does |
|---|---|---|
| `PORT` | 8000 | The one port the app listens on (all addresses). Most container hosts set it |
| `RESET_HOUR_UTC` | 10 | Hour of the nightly reset, in UTC |
| `RESET_EVERY_SECONDS` | unset | Reset every N seconds instead (at least 5), to try the reset: `docker run --rm -p 8000:8000 -e TABBY_MODE=showcase -e RESET_EVERY_SECONDS=60 tabby` |

Any container host can run it: point it at the image, let it set `PORT`, and use
`GET /api/config` as the health check (the image's own `HEALTHCHECK` does the same).
There are no secrets to configure. CI builds the image and smoke-tests it on every push.

Also in the app: editing and deleting open outings, Mark as paid, saved splits, a
copy-to-group-chat summary, an activity feed, insights and awards, and receipt scanning
on macOS.

## Accounts (optional)

From source, accounts are off unless you set `FIREBASE_PROJECT_ID`: `python app.py` runs
with the Viewing as picker, as in [Quick start](#quick-start). In the Docker image it's
the other way round: the default mode, `product`, requires accounts and won't start
without the Firebase settings (`TABBY_MODE=showcase` runs with no accounts). Accounts
mode signs people in with [Firebase Authentication](https://firebase.google.com/docs/auth),
against a real Firebase project or, locally, the free Auth emulator:

- **In the browser:** a Sign in screen (Continue with Google, or email and password)
  replaces "Who are you?"; the first time, you pick the name your friends see; Sign out
  sits in the top bar where Viewing as was. A member's group hub has **Invite friends**,
  which makes a link (`/join/<token>`, valid for 7 days) to copy into your group chat. A
  friend who opens it signs in, comes back to the same page and taps Join.
- **On the server:** every API request (except `GET /api/config`) needs
  `Authorization: Bearer <Firebase ID token>`, verified each time; anything else is 401.
  You see only your own groups and the people in them. Someone else's group, outing or
  settle-up answers the same 404 as one that doesn't exist.
- The `/inbox` page and its links are off (the mock inbox shows every group's requests).

| Variable | What it does |
|---|---|
| `FIREBASE_PROJECT_ID` | Turns accounts mode on: tokens must come from this Firebase project |
| `FIREBASE_API_KEY`, `FIREBASE_AUTH_DOMAIN` | The web app config from the Firebase console (Project settings, Your apps). Not secret (every Firebase web app sends them to the browser), but kept out of the repo: `/api/config` passes them to the browser. Required unless the emulator is used |
| `FIREBASE_AUTH_EMULATOR_HOST` | Optional, local runs only: use the [Auth emulator](https://firebase.google.com/docs/emulator-suite/connect_auth) (for example `127.0.0.1:9099`) instead of Firebase. The server then accepts unsigned tokens, so the app refuses to start unless it listens on 127.0.0.1, localhost or ::1. Never set it on a real server |

Accounts mode needs one extra package, kept out of `requirements.txt` so the container
and plain runs stay small (`requirements-dev.txt` includes it, for the tests).

**Locally, with the Auth emulator** (`firebase-tools` is a frontend devDependency, so
nothing is installed globally; the Auth emulator runs on Node, no Java needed). `demo-tabby` is a "demo-" project id,
which Firebase treats as emulator-only: no real project is involved.

```
.venv/bin/pip install -r requirements-accounts.txt
cd frontend
npx firebase emulators:start --only auth --project demo-tabby
```

Then, in a second terminal at the repo root:

```
FIREBASE_PROJECT_ID=demo-tabby FIREBASE_AUTH_EMULATOR_HOST=127.0.0.1:9099 .venv/bin/python app.py
```

Open http://127.0.0.1:8000, create an account with any email, or use Continue with
Google (the emulator shows its own stand-in Google window). Add `--product` to that
command to run the full product server instead (waitress, no scanning, unfinished
settle-ups resumed at start). To be several friends at once, use separate browser
profiles or private windows: everything, invite links included, is on 127.0.0.1.

**End to end:** `npm run e2e:accounts` in `frontend/` starts the emulator, the app (in
accounts mode, a throwaway data folder) and Chrome, and walks three people through it:
Alex signs up, creates a group, adds an outing and makes an invite link; Sam signs up
from the link and joins; Nova (Google) sees no groups and gets not-found for Alex's
group; Alex settles up and every request is delivered. It also runs check:phone's
layout checks on the new screens at 375 and 1280px. CI runs it on every pull request.

**With a real Firebase project** (the owner's step: it needs a Google account): create
a project, add a web app, enable the Google and Email/Password sign-in providers, add
your domain to Authentication's authorized domains, then start the app with
`FIREBASE_PROJECT_ID`, `FIREBASE_API_KEY` and `FIREBASE_AUTH_DOMAIN` set.

No service account or key is needed (verifying ID tokens uses Google's public
certificates), and none is in the repo. Accounts mode is never on in `--demo`,
`--demo-slow` or `--public-demo`; startup prints which mode is on. The Firebase SDK is
loaded only in accounts mode, as its own file, so Viewing-as visitors never download it.
Decisions 161-176.

## How exactly-once works

```mermaid
flowchart LR
  B["Browser (React)"] -->|"JSON"| A["Flask API (app.py)"]
  A -->|"shares, balances, fewest payments"| S["split.py"]
  A -->|"starts a subprocess per settle-up"| R["runner.py (the sender)"]
  R -->|"POST /payment-requests + Idempotency-Key"| M["service.py (mock payment service)"]
  M --> I["/inbox (read-only page)"]
  A --- DB1[("data/app.db")]
  R --- DB2[("data/runs/settle-up-N.db (one per settle-up)")]
  M --- DB3[("data/service.db")]
```

The app never splits money itself (every amount comes from `split.py`) and never sends
a request itself (only `runner.py` does). Each component has its own SQLite file.

**Each payment request is one step**, and the sender handles steps strictly one at a
time, in order:

1. In one transaction: mark the step `IN_PROGRESS` and save a new random key.
2. Send the request with that key.
3. The service records the request and the key (with its response) in one transaction,
   and commits before answering.
4. The sender saves the response and marks the step `COMPLETED`.

**The sender can die between any two of these.** There are four places, called windows:

| Window | Sender crashed... | Sender's database says | Request recorded? | On restart |
|---|---|---|---|---|
| A | before step 1 | `PENDING`, no key | No | Start the step normally |
| B | after step 1, before the request arrives | `IN_PROGRESS`, key T | No | Retry with T: the service records it for the first time |
| **C** | **after the service recorded it, before step 4** | `IN_PROGRESS`, key T | **Yes** | Retry with T: the service returns its saved response |
| D | after step 4 | `COMPLETED` | Yes | Skip it |

- **Window C is the one that matters.** The request was recorded, but the sender never
  wrote that down. A naive retry would ask Drew for $21.22 twice. A demo that crashes
  *after* step 4 (window D) proves only checkpointing.
- **B and C look identical to the sender**: `IN_PROGRESS` with key T, either way. It
  can't know whether the request arrived, so it always retries with the same key. That's
  safe in both cases: in B the service records the request for the first time, and in C
  it sees a key it already knows and replays the saved answer. It never generates a new
  key for a step that has started.
- **The retry sends the stored request**, the copy in the sender's database, never a
  recomputed one. If the event's payments no longer match what was stored, the sender
  refuses to start.
- **Crashes are real.** The crash is `os._exit(7)` at a named point (`CRASH_AT`,
  `CRASH_ON_STEP`), which skips all cleanup like a real kill, and the tests run the
  sender as a separate process.
- **The negative control.** The same window-C crash against `service.py --no-dedup`
  (deduplication off) gives a duplicate request. That shows the "no duplicate" result
  comes from the key plus the service's dedup, not from luck or timing.

| Claim | Proven by |
|---|---|
| Window C: after resume, one request per payment, and one `REPLAY` line | [tests/test_crash.py](tests/test_crash.py) `test_window_c_resume_does_not_duplicate` |
| Negative control: the same crash with dedup off gives 4 requests instead of 3 | [tests/test_crash.py](tests/test_crash.py) `test_window_c_without_dedup_duplicates` |
| Window B: the retry is the first request the service sees | [tests/test_crash.py](tests/test_crash.py) `test_window_b_resume_sends_for_the_first_time` |
| Windows A and D | [tests/test_crash.py](tests/test_crash.py) `test_window_a_resume_starts_step_normally`, `test_window_d_resume_skips_completed_step` |
| Window C through the whole app (Approve, crash, Resume): each of the 6 requests once | [tests/test_settle_up.py](tests/test_settle_up.py) `test_crash_in_window_c_then_resume_sends_each_payment_once` |
| The same through the app with dedup off: 7 requests | [tests/test_settle_up.py](tests/test_settle_up.py) `test_crash_in_window_c_without_dedup_duplicates` |
| A kill from outside (SIGKILL) while waiting for the answer, then resume | [tests/test_unplanned_crash.py](tests/test_unplanned_crash.py) `test_runner_killed_while_waiting_then_resumed_sends_each_request_once` |
| A key still deduplicates after the service is killed and restarted | [tests/test_service.py](tests/test_service.py) `test_same_key_across_kill_and_restart_gives_one_payment_request` |
| A changed event is refused before anything is sent | [tests/test_runner.py](tests/test_runner.py) `test_changed_event_file_is_refused_before_any_request` |

### Crash grid

The tests above crash once per window. `python crash_grid.py` crashes the sender at every
point (A-D) on every payment of the 6-payment sushi bill (`tests/fixtures/sushi_dinner.json`),
24 runs, resumes each, and checks the service's database: each payment recorded exactly
once, with the stored payload and key, every step `COMPLETED` with its response saved.
Then it runs the same 24 cells against planted bugs: copies of `runner.py` or
`service.py` in a temp folder with one small patch each (the originals are never
touched), to show which crash catches which bug. Output from a real run (about 12 s):

```
real: guarantee held in 24/24 cells
M1 new token on retry: caught by after_effect on 6/6 payments (DUP); missed by before_intent, after_intent, after_complete
M2 no dedup: caught by after_effect on 6/6 payments (DUP); missed by before_intent, after_intent, after_complete
M3 token saved after sending: caught by after_effect on 6/6 payments (DUP); missed by before_intent, after_intent, after_complete
M4 COMPLETED before the effect: caught by after_intent on 6/6 payments (MISSING), after_effect on 6/6 payments (NORESP); missed by before_intent, after_complete
M5 dedup lookup removed, key insert kept: caught by after_effect on 6/6 payments (MISSING, NOFINISH); missed by before_intent, after_intent, after_complete
M6 started steps skipped on resume: caught by after_intent on 6/6 payments (MISSING), after_effect on 6/6 payments (INCOMPLETE); missed by before_intent, after_complete
```

The three classic duplicate bugs (a new key on retry, no dedup, the key saved only after
sending) show up only in window C, which is why it's the main demo. `--json` prints every
cell. The full grid runs in CI and with `pytest --run-slow`.

### One layer up: Approve

The Approve screen makes a key when it opens and sends it with Approve. The app database
has a UNIQUE constraint on that key, and the check and insert run in one `BEGIN
IMMEDIATE` transaction. A repeat returns the existing settle-up and starts no sender;
the same key with a different body is refused (422).

| Claim | Proven by |
|---|---|
| A double-submitted Approve creates one settle-up and one set of requests | [tests/test_settle_up.py](tests/test_settle_up.py) `test_double_submitted_approve_creates_one_settle_up` |
| Five concurrent Approves with one key create one settle-up | [tests/test_settle_up.py](tests/test_settle_up.py) `test_concurrent_approves_create_one_settle_up` |
| The same key with a different body is refused | [tests/test_settle_up.py](tests/test_settle_up.py) `test_same_key_different_body_is_refused` |

### Watch it in a terminal

`./demo.sh` (press Enter at each pause) runs the core alone, with no browser. It splits
the 7-person sushi bill into 6 requests and crashes the sender in window C on payment 3
(Drew → Alex, $9.22), twice:

- **Dedup on:** 3 requests at the crash, one `REPLAY` line on resume, **6** at the end.
- **Dedup off** (the negative control): the same crash and the same retry give **7**,
  with Drew's two requests marked `DUPLICATE` in the inbox.

## The money

All math is in [split.py](split.py), in integer cents with exact fractions; the browser
only formats the results. Every number below is copied from a hand-worked fixture.

- **Exact shares, rounded once.** Each person's share is an exact fraction, summed
  across the whole event, then rounded to cents once, by largest remainder (ties broken
  alphabetically). The shares add up to the total exactly, to the cent.
- **Tax and tip in proportion** to what each person ate, after discounts. A discount is
  a negative-price item.
- **The fewest payments, by exact search.** The search splits the people into as many
  groups that sum to zero as possible, since a group of m people settles in m − 1
  payments. It's exponential, so a group is capped at 10 people.

**One receipt: [tests/fixtures/sushi_dinner.json](tests/fixtures/sushi_dinner.json).**
A real 7-person bill (names changed), paid by Alex: items with a −$17.00 BOGO discount,
tax $8.26 and tip $23.40. Expected shares:

| Alex | Blair | Casey | Drew | Emery | Finley | Gray |
|---|---|---|---|---|---|---|
| $8.78 | $28.53 | $31.16 | $9.22 | $17.99 | $17.99 | $17.99 |

That's 6 payments, each to Alex. The arithmetic for one share, from the walkthrough:
Drew's $7.00 roll is 7% of the $100.00 of food after the discount, so Drew also pays 7%
of the $31.66 in tax and tip ($2.2162), giving $9.22.

**Two outings, netted:
[tests/fixtures/groups/group_two_outings.json](tests/fixtures/groups/group_two_outings.json).**
The same sushi bill plus late-night tacos: Casey paid $36.00, split evenly by Alex,
Casey and Drew. Settled one outing at a time, that's **8** payments
(`payments_if_settled_separately_count`). Netted across both, Casey's $12.00 taco credit
cancels most of her $31.16 sushi share, so she pays Alex **$7.16** once, instead of two
payments going opposite ways. That makes **6** payments in all: Blair $28.53, Casey $7.16,
Drew $21.22, and Emery, Finley and Gray $17.99 each, all to Alex, who is owed $110.88.

**Fewest, not just few:
[tests/fixtures/greedy_loses.json](tests/fixtures/greedy_loses.json)** is a case where
the obvious greedy method (largest debtor pays largest creditor) needs 4 payments and
the exact search finds 3.

| Claim | Proven by |
|---|---|
| Every fixture's shares and payments match the hand-worked answer exactly | [tests/test_split.py](tests/test_split.py) `test_fixture_shares_match`, `test_fixture_payments_match` |
| Shares add up to the total; everyone ends at zero | [tests/test_split.py](tests/test_split.py) `test_fixture_invariants` |
| 300 seeded random events: zero balances, and as few payments as an independent brute force | [tests/test_split.py](tests/test_split.py) `test_random_events_settle_with_the_exact_minimum` |
| Greedy needs more payments than the minimum | [tests/test_split.py](tests/test_split.py) `test_greedy_uses_more_payments_than_the_minimum` |
| The same event always gives byte-identical output | [tests/test_split.py](tests/test_split.py) `test_same_event_gives_byte_identical_output` |
| The sushi bill entered through the app's API gives exactly the fixture's shares | [tests/test_app.py](tests/test_app.py) `test_sushi_fixture_through_api_gives_exact_shares` |
| The two outings through the API give exactly the fixture's balances and 6 payments | [tests/test_balances.py](tests/test_balances.py) `test_group_fixture_through_api_gives_exact_balances_and_payments` |

## Tests

```
.venv/bin/python -m pytest
```

The crash tests start the service and the sender as real subprocesses. They crash the
sender with `os._exit(7)` at a named point, or kill it with SIGKILL, then count requests
by reading the service's SQLite file directly. The full run takes about 30 seconds.
The full crash grid is marked slow and left out by default; `--run-slow` adds it (about
12 seconds more).

The frontend tests (vitest) and the phone check need Node (tested with 24.15.0):

```
cd frontend
npm install
npm test
npm run check:phone
```

`npm run check:phone` starts its own `app.py --demo` on ports 8100/8101 with a
throwaway data folder. It walks every page at 375 px (as a touch phone) and 1280 px in
your installed Google Chrome, and fails on sideways scrolling, anything cut off, or a
tap target under 44 px. `.venv/bin/python scan_eval.py` scores receipt scanning against
hand-labeled receipts.

[CI](.github/workflows/ci.yml) runs pytest on Python 3.12 and 3.14, the crash grid, vitest, and
`npm run check:phone` on Linux for every pull request and every push to `main`, and fails
if `frontend/dist` doesn't match a fresh build. Nothing skips on Linux: the scanner
tests use a fake scanner and recorded Apple Vision replies, so only real scanning needs
a Mac.

To change the frontend: `npm run dev` (http://localhost:5173, with `/api` going to Flask
on 8000), then `npm run build`, and commit `frontend/dist` with the source change.

## How it was built

Tabby was built with Claude Code under written rules: one milestone at a time, a plan
approved before any code, hand-worked fixtures I wrote as the source of truth for
money, and every design choice recorded (over 140 numbered decisions in
[docs/decisions.md](docs/decisions.md)), with a dated [engineering log](docs/engineering-log.md). It
began as a class project, a crash-resilient task runner that became the payment
requester for a bill splitter, and the graded version is tag `final-submission`.

**One bug, caught before it shipped.** The mock service was first a single-threaded
server. With a browser holding an idle connection open to the inbox page, the sender's
next POST waited behind it until the sender's 5-second timeout, and `demo.sh` stopped
with `DEMO FAILED: expected exit code 7, got 3`
(before: [terminal](docs/evidence/debug-before-single-threaded.png),
[browser](docs/evidence/debug-before-browser.png)). The fix was a threaded service,
with the sender still strictly sequential (after:
[terminal](docs/evidence/debug-after-threaded.png),
[browser](docs/evidence/debug-after-browser.png)).
[tests/test_inbox.py](tests/test_inbox.py) `test_idle_connection_does_not_block_a_post`
failed against the old server and passes on the threaded one.

Another catch came at planning time: a UNIQUE key column on the service's effects table
would have made the negative control impossible, since with dedup off the same key must
be able to produce two requests. That's why the service has two tables:
`payment_requests` for the effects, and `idempotency_keys` for the uniqueness and the
saved responses.

## Limitations

- **Not hosted.** Tabby runs on your machine (or phones on your Wi-Fi, in Viewing-as
  modes); nobody can open it over the internet unless you deploy it yourself.
- **Mock payments only.** The service stands in for something like Venmo. The app sends
  payment *requests*; it never moves money, and people mark requests paid themselves.
- **Viewing as isn't login.** Anyone can pick any name. The membership check on changes
  stops honest mistakes, not someone pretending to be a member. Real accounts are an
  option on the server ([Accounts](#accounts-optional)); the browser sign-in is built too.
- **Receipt scanning needs macOS** (Apple Vision, on your machine; the photo isn't
  saved). Elsewhere the button is hidden.
- **At most 10 people** per group settle-up, because the exact fewest-payments search is
  exponential.
- **Process crashes only.** Recovery relies on SQLite keeping each commit. Power loss,
  a corrupted disk or a deleted database file are out of scope.
- **One sender per run database**, and keys are kept forever (a real service expires
  them, which reopens the duplicate window).
- **Items are split equally** among the people who shared them, and **names are
  identities**: two different people called Alex are one person.

The full list is in [docs/limitations.md](docs/limitations.md).

## Project layout

| Path | What it is |
|---|---|
| [split.py](split.py) | Split engine: a pure function from an event (receipts) to exact shares and the fewest payments |
| [runner.py](runner.py) | The sender: one step per payment request, its own SQLite file, resume and crash injection |
| [service.py](service.py) | Mock payment service: deduplicates by `Idempotency-Key`, read-only `/inbox` page, `--no-dedup` |
| [app.py](app.py) | Flask JSON API; serves the built frontend; starts the service and a sender per settle-up |
| [store.py](store.py) | The app database: schema, seed data, locking triggers |
| [accounts.py](accounts.py) | Accounts mode: the switch and the Firebase ID token verifier |
| [settleup.py](settleup.py) | Starts and watches sender subprocesses; reads each run's status |
| `insights.py`, `summary.py`, `activity.py` | Group insights and awards, copy-to-group-chat text, the activity feed: pure functions |
| `scan.py`, `scan_parser.py`, `scanners.py`, `scan_eval.py` | Receipt scanning (Apple Vision), its parser and checks, and the accuracy report |
| [demo.sh](demo.sh) | The terminal demo with the negative control |
| [serve.py](serve.py), [live_demo.py](live_demo.py), [Dockerfile](Dockerfile) | The container entry (`TABBY_MODE`), the showcase's nightly reset and the product's nightly backup, and the one image |
| [crash_grid.py](crash_grid.py) | Every crash point x every payment, against the real code and planted bugs |
| [frontend/](frontend/) | React + Vite app; `frontend/dist` is the committed build; `scripts/` holds the phone check and the screenshot script |
| [tests/](tests/) | pytest suite; [tests/fixtures/](tests/fixtures/) holds the hand-worked events and groups |
| [.github/workflows/ci.yml](.github/workflows/ci.yml) | CI: pytest, the crash grid, vitest, the `frontend/dist` freshness check, the phone check and the Docker image smoke test |
| [examples/](examples/) | An example event file for `runner.py --event` |
| [docs/](docs/) | The [engineering log](docs/engineering-log.md), the [roadmap](docs/process/roadmap.md), the numbered [decisions](docs/decisions.md), the [known limitations](docs/limitations.md), README images and debugging evidence |
| [DEMO.md](DEMO.md), [DESIGN.md](DESIGN.md), [CLAUDE.md](CLAUDE.md) | The walkthrough, the design system, and the project's rules and invariants |

## License

MIT. See [LICENSE](LICENSE).
