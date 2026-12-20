# Roadmap

Read this together with [CLAUDE.md](../../CLAUDE.md) (rules and invariants) and [decisions.md](../decisions.md) (numbered decisions). They apply to every milestone here.

## How every milestone works

A builder session builds each milestone and a project-manager (PM) session audits it. The owner delegated plan approval and design decisions to the PM (2026-12-19); CLAUDE.md's How to work has the full rules.

1. **One milestone at a time.** Branch off `main` (or off an unmerged branch the milestone builds on), named `portfolio/<short-name>`, `stretch/<short-name>` or `docs/<short-name>`. Never commit to `main`.
2. **Plan first.** Grep [decisions.md](../decisions.md) for the area being changed. The plan lists the files, any schema change, and the decision numbers it relies on or changes; the PM approves it.
3. **New decisions** are appended to decisions.md with the next number and status `AGENT-DECIDED`; the owner reviews them later and may overturn them.
4. **Money or count logic needs expected values worked out independently of the code,** before the code is written, and flagged for the owner's review. Owner-written fixtures are never changed.
5. **Bugs get a failing test first.** Show it failing on the old code, then fix.
6. **Protect the core.** Don't change `split.py` results, `runner.py`, `service.py` or the idempotency/crash logic: stop and report instead. All existing tests must pass unchanged.
7. **Finish:** new decisions in decisions.md, rebuild and commit `frontend/dist` (and run `npm run check:phone`) for UI changes, update DEMO.md (the walkthrough) wherever behavior changed, commit, then a `Notes:` commit in `docs/engineering-log.md`. Report the new pytest and vitest counts and the decision numbers used.
8. **Push and merge.** The builder commits but never pushes. The PM pushes and opens the PR after its audit. Only the owner merges, with merge commits.

## Next, in order

1. **P1: rebrand and clean up.** The name Tabby, an MIT license, course material removed, process docs under `docs/`.
2. **P2: README for a stranger.** What it is, why it's interesting, how to run it and its tests, in a few minutes of reading.
3. **P3: CI.** GitHub Actions running pytest and vitest on every push and PR. **Done on `portfolio/p3-ci`, merged (PR #12)** (decisions 144-147): pytest on 3.12 and 3.14, vitest, a `frontend/dist` freshness check and `check:phone`, all on Linux. No test needed a Linux skip: the scanner tests use a fake scanner and recorded replies.
4. **S-E: crash harness.** Every crash point × every payment, resume each, run against planted bugs, and report which crash catches which bug. **Done on `portfolio/se-crash-harness` (stacked on P3), merged (PR #13)** (decisions 148-151): `crash_grid.py`; the real code passes 24/24, and all six planted bugs are caught, the three duplicate bugs only in window C.
5. **P4: live demo.** One container with seeded data, reset nightly, with a demo banner and scanning hidden. The inbox is served through the Flask app as a read-only proxy to the local service, so it works from a phone and when deployed; the service keeps listening on 127.0.0.1 only. **Code done on `portfolio/p4-live-demo` (stacked on S-E), merged (PR #14)** (decisions 152-160): `app.py --public-demo` (banner, no scanning, waitress, a 256 KB body limit), `GET /inbox` through the app (which also fixed the phone limitation), `live_demo.py` (the nightly reset), a `Dockerfile`, and a CI job that builds and smoke-tests the image. Deploying it to a host is optional; the owner chose to keep Tabby local for now (decision 186).
6. **X2: Firebase login, last.** Replaces Viewing as and `X-Viewer-Id`; the Firebase Auth emulator locally, ID tokens checked on the server, no credentials in the repo; Viewing as stays as demo mode when Firebase isn't configured.
   - **Part 1, accounts on the server: done on `portfolio/x2-auth-backend` (stacked on P4), merged (PR #15)** (decisions 161-169). Accounts mode when `FIREBASE_PROJECT_ID` is set and no demo flag: Firebase ID tokens verified on every request (firebase-admin, offline for emulator tokens), a route access table checked before every view (a stranger's ids and unknown ids get the same 404), filtered lists, `/api/me` sign-up, invite links, no inbox. A route walker test classifies every route.
   - **Part 2, browser sign-in: done on `portfolio/x2-sign-in` (stacked on part 1), merged (PR #16)** (decisions 170-176). The Firebase web SDK, loaded only in accounts mode (its own chunk); Sign in with Google or email and password; Finish signing up; Sign out in the top bar; the ID token on every request (one refresh and retry on a 401); Invite friends on the hub and the `/join/<token>` page; the emulator only on a loopback address; `npm run e2e:accounts` against the real Auth emulator, in CI.
   - **Optional owner steps:** a real Firebase project (web app, Google and Email/Password providers, authorized domains) and deploying with accounts. Both need the owner's Google account; the owner chose to stay local for now (decision 186).
7. **P5: two runtime modes.** One codebase and one Docker image, chosen by `TABBY_MODE` (`product`, the default, or `showcase`), deployable twice from the same image (owner decision 2026-12-20, decision 177). **Done on `portfolio/p5-two-modes`, merged (PR #17)** (decisions 177-185): `app.py --product`, `serve.py` (the container entry and the product supervisor with a nightly cold backup), automatic resume of unfinished settle-ups at start, the in-app "Requests to you" page, one image with both modes smoke-tested in CI, `docs/operations.md` for backup and restore.

## Optional later

- **Insights round 2.** Kind payment stats now that Mark as paid exists (never shaming ones).
- **Scan backends: Ollama and Claude.** The scanner is already pluggable (decision 113): add `ollama` (local model, `RECEIPT_SCANNER=ollama` + `OLLAMA_MODEL`) and `claude` (`RECEIPT_SCANNER=claude` + `ANTHROPIC_API_KEY`, from the environment only), each recorded and scored with `scan_eval.py` against the same labels. An API key alone never sends a photo out.
- **Activity: highlight the viewer's lines.** The feed stays group-wide (decision 133; the owner chose no "Just me" filter). Optionally highlight lines that involve the viewer: they acted, they're the payer or payee of a mark, they were added, or they're on that outing's receipts. Display only; needs owner fixture lines for which entries count as involving whom.
- **Dark mode.** New token values only; DESIGN.md is light mode today.
- **Scanner name cleanup.** Merchant-name noise from OCR, and quantities left in item names ("2 Horchata"), checked against the owner's labeled scans.

## Dropped

- **Weighted shares.** A shared item is split equally; that stays a stated limitation.
- **S3: gratuity on pre-discount prices as an option.** It would change how `split.py` allocates tip (decision 15), and the core is protected.

## Done

Merges on `main`'s history (`git log --merges --oneline main`):

- 1b9e4c0 (PR #1): README covering what the app does, the frontend tests and the phase 2 scope.
- 23469f7 (PR #2, `web-app`): the core web app, W1-W4: add-outing flow, Home and group hub with running balances, Approve and settle-up through `runner.py` with live status and Resume, polish and the DEMO.md walkthrough.
- 3d455b3 (PR #3): confetti polish; X1 insights and awards with the seeded Roommates history; the membership check on writes (`X-Viewer-Id`); the tabbed group hub; the DEMO.md walkthrough rewrite.
- 7ef01fc (PR #4, tag `final-submission`): S-A Mark as paid (decisions 106-112), checked against the owner's `group_two_outings_paid` fixture; fix for hub tabs showing every panel at once.
- 3102a69 (PR #5, into `dev`): S-C everyday editing (decisions 123-131): edit and soft-delete an open outing with revisions, saved splits, copy-to-group-chat text checked against `group_two_outings_summary`.
- cb684b4 (PR #6, `dev` into `main`): S-C above, and X3 receipt scanning with the free Apple Vision scanner (decisions 113-122). Python turns printed text into cents and flags anything that doesn't add up, never correcting it. Accuracy against the owner's labels: all money right 8/8, silently wrong 0/8.
- 664d65e (PR #7): S-D group life. The activity feed (decisions 132-137), checked against `group_activity.json`, and phone polish (decisions 138-141, which did S8) with `npm run check:phone`.
- 7ef6682 (PR #8): phone polish 2, fixes from the owner's real-phone test (decisions 142-143).

## History: phases 1-4

The original milestone plan, moved here from CLAUDE.md. Kept as a record; phase 4's X2 is still ahead (see Next, above).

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
