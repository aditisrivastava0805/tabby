# Walkthrough

A hands-on tour of the whole app, for someone who just cloned the repo. Each step says
what to click and what you should see. Everyone in it is a seeded, made-up person, and
every number comes from a hand-checked fixture in `tests/fixtures/`, so you can check
it yourself.

It takes about 20 minutes. Sections 1-6 are the app; section 7 breaks it on purpose;
sections 8-9 cover the tests and the limits.

---

## 1. Quick start

You need Python 3.12 or newer (tested on 3.12 and 3.14). Node is only needed for the
frontend tests (section 8).

```
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python app.py --reset --demo
```

You should see:

```
DEMO: added the Roommates sample history (seeded, never sent)
app:   http://127.0.0.1:8000
inbox: http://127.0.0.1:8001/inbox  (service log: .../data/service.log)
DEMO MODE: the settle-up screen offers a crash on payment K
```

- `--reset` deletes everything in `data/` and starts fresh: 12 people (Alex, Blair,
  Bob, …) in three groups.
- `--demo` adds a crash control to the Settle up screen, shows the sender's log on the
  status page, and adds a fourth group, **Roommates**, with three months of sample
  history.
- One command runs two programs: the app on port 8000, and a mock payment service on
  port 8001 that stands in for something like Venmo. If 8001 is taken, the startup
  lines print the port it used instead.

Open **http://127.0.0.1:8000** in one tab and **http://127.0.0.1:8001/inbox** in a
second. The inbox says "No payment requests yet" and refreshes itself every 2 seconds.

**"Who are you?"** The app has no login. Instead you pick who you are, and the app
shows your groups and balances, and lets you change only the groups you're in. That's
**Viewing as**, a stand-in for login, not real authentication: anyone can pick any
name. Pick **Alex**. You can switch later from **Viewing as** in the top bar.

---

## 2. Groups

**You should see** *Your groups*: **Pizza night**, **Sushi crew** and **Weekend trip**,
each with its members' avatars and "No outings yet." Alex is in all three.

**Roommates isn't there**, because Alex isn't in it. Its members are Kai, Lane, Morgan,
Noor and Quinn. Open it directly: **http://127.0.0.1:8000/groups/4**.

- You can read everything, but there's no **Add an outing** and no **Settle up**.
  Instead: "👀 You're not in this group — switch Viewing as to a member to make
  changes."
- The server checks this too: a change from a non-member is refused with a 403, even if
  someone bypasses the page.

Switch **Viewing as** to **Kai**: Roommates is now on Home, and its hub has its
buttons back. **Switch back to Alex** before section 3.

---

## 3. Add an outing

### An itemized receipt: Sushi night

Home → **Sushi crew** → **Add an outing**. The flow has 5 steps, with Back and Next on
each.

1. **Who's this outing with?** Sushi crew is already picked. Name: `Sushi night`.
   **Next**.
2. **Add the receipt.** Click **Import a sample receipt** → **Sushi dinner** ("1
   receipt · Alex, Blair, Casey, Drew, Emery, Finley, Gray"). You should see "Imported
   the receipt. Check it over, then tap Next."
   - The items fill in, including a **BOGO discount of −17.00**: a discount is just a
     line with a minus price.
   - Tax **8.26** and Tip **23.40**, as printed on the receipt. Who paid: **Alex**.
   - In **Total printed on the receipt**, type `131.66`. **Next**.
3. **Receipt results.** Every line, then Tax, Tip and **Total $131.66**, with "✓
   Matches the receipt total". If the items didn't add up to the printed total, you'd
   get a warning, though you could still continue. **Next**.
4. **Who had what?** Already filled in from the sample. *Each person's share so far*
   shows the totals live. (Refresh the page if you like: the draft comes back where you
   left it.) **Next**.
5. **Review and save**: "Nothing is sent. This just saves the outing." Each person has
   a card with Share, Paid and a badge:

   | Person | Share | Badge |
   |---|---|---|
   | Alex | $8.78 | is owed $122.88 (paid $131.66) |
   | Blair | $28.53 | owes $28.53 |
   | Casey | $31.16 | owes $31.16 |
   | Drew | $9.22 | owes $9.22 |
   | Emery, Finley, Gray | $17.99 each | owes $17.99 |

   Click **Save outing**. You land on the outing's page with "Outing saved!"

**Why each share is what it is.** All the math happens in Python (`split.py`), in whole
cents. The browser only formats the results.

- **Discounts come off before tax and tip are shared.** The items add up to $117.00,
  and after the −$17.00 discount the food is **$100.00**.
- **Tax and tip together are $31.66**, shared in proportion to what each person ate.
- **Drew** had one $7.00 roll ("What Drew had": tofu tempura roll, $7.00, just them).
  That's 7% of the $100.00 of food, so Drew also pays 7% of $31.66 = $2.2162. In total,
  $7.00 + $2.2162 = **$9.22**.
- **Casey** had two $17.00 rolls, minus the $17.00 BOGO discount, plus a sixth of the
  $40.00 sake set (split 6 ways) = $23.6667. Add 23.6667% of $31.66 and you get
  **$31.16**.
- **Rounding** happens once, at the end, and the leftover cents go to the largest
  fractions. So the seven shares add up to exactly $131.66, not a cent more or less.

### Scan a receipt (macOS only)

On step 2, **Scan receipt** takes a photo of a paper receipt instead of typing it. It is
read on your Mac by Apple Vision: free, no key, nothing sent anywhere, and **the photo
is never saved**. The items, tax, tip and printed total fill in; pick who paid and
check every line, because a scan is only a suggestion. If what was read doesn't add up
(a missed item, a misread amount, an item below the total), a warning says so; nothing
is corrected for you. Then continue as usual. On other systems the button is hidden.

**On a phone** (see "Try it on a phone" below), the one button becomes two: **Take a
photo** opens the rear camera straight away, and **Choose a photo** picks one you
already took. The photo goes to the Mac running the app, is read there, and still isn't
saved.

### Try it on a phone

Start the app with `--host 0.0.0.0` (`.venv/bin/python app.py --demo --host 0.0.0.0`)
and open `http://<your Mac's LAN IP>:8000` on a phone on the same Wi-Fi. Every screen
fits at phone width with no sideways scrolling, every button and link is at least 44px
to tap, and the main action sits under your thumb: Back/Next in the add-outing flow,
**Approve and send**, and **Resume** are pinned to the bottom of the screen, and **Mark
paid** fills its row. On a phone the four hub tabs share the width.

One thing doesn't work from a phone yet: the **inbox** links on the status page point at
`127.0.0.1`, which on the phone means the phone itself, because the payment service only
listens on the Mac. Open the inbox on the Mac instead.

### Saved splits

On step 4, after tapping the six people on the fruit sake set (everyone but Drew),
click **Save these people** under it and name it "Sake crew". From then on "Sake crew"
sits next to **Everyone** and **Clear** under every item in this group, and one tap
picks those six. **Saved splits** at the top of step 4 lists them with **Remove**. They only pick
people; they never change an amount.

### An even split: Late-night tacos

Click **See group balances** (or go back to the group) → **Add an outing**.

1. Name: `Late-night tacos`. **Next**.
2. Click **Split evenly**. Who paid: **Casey**. Total: `36.00`. (The receipt's
   name is already filled in as "Receipt"; you can rename it to `Tacos`.) **Next**.
3. **Total $36.00**. **Next**.
4. **Who's splitting it?** Tap **Alex**, **Casey** and **Drew**. **Next**.
5. Review: Alex, Casey and Drew each have a **$12.00** share, and Casey is owed $24.00.
   **Save outing**.

---

## 4. The group hub

Go to **Sushi crew**. The hub has a header, then four tabs.

**The header** (above the tabs):

- **You're owed $110.88 · 2 open outings**. Alex is owed $122.88 for sushi and owes
  Casey $12.00 for tacos, and the two are netted.
- **6 payments settle everything (instead of 8)**. Settling each outing on its own
  would take 6 + 2 = 8 payments. Netted across both, Casey's $12.00 taco credit cancels
  most of her $31.16 sushi share, so she pays Alex **$7.16** once, instead of two
  payments going opposite ways.
- **Settle up**, top right. Members only.
- **Copy for group chat**. Click it and paste anywhere: the text lists both open
  outings ("Sushi crew: 2 open outings, $167.66 in all") and the 6 payments below.
  Python builds the text from the same numbers the hub shows; the browser only copies
  it. Over plain http on a LAN address, where the modern clipboard is off, it falls
  back to the older copy command, and if that fails too it shows the text to copy by
  hand.

**The tabs.** The tab is kept in the URL (`?tab=history`, `?tab=insights`,
`?tab=activity`), so
refresh, Back/Forward and shared links keep it. The arrow keys move between tabs.

- **Outings** (the default):
  - **Add an outing**, then **Open outings** (Sushi night $131.66, Late-night tacos
    $36.00).
  - **If you settled up now**: who pays whom. Blair pays you $28.53, Casey $7.16, Drew
    $21.22, and Emery, Finley and Gray $17.99 each.
  - **Everyone's balance**, with each person's share and what they paid.
- **History**: "No settle-ups yet."
- **Insights**: this group's numbers.
  - Total spent **$167.66** across 2 outings.
  - Average tip **20.0%** on 1 tipped receipt, before discounts ($23.40 ÷ $117.00).
  - Awards: **Card Down** Alex and Casey ("fronted 1 of 2 outings"), **Always There**
    Alex, Casey and Drew, **Big Appetite** Casey ("$31.16 across 1 itemized
    receipt"), and **Sharing Is Caring** Emery and Finley ("shared 2 items with
    others").
- **Activity**: who did what, newest first. Right now: **Alex added Late-night
  tacos**, then **Alex added Sushi night**, each with its time and a link to the
  outing. Each line is written in the same database transaction as the change itself,
  so the feed can't show something that didn't happen, or miss something that did. A
  repeat that changes nothing (a retried Save, a double-click) adds no line. The tab
  fetches again each time you open it.

### Fix a mistake: edit or delete an outing

Try this on a throwaway outing so the numbers above stay right: add "Coffee" to Sushi
crew (Alex paid $10.00, split evenly by Alex and Blair).

1. Open it. Under the header are **Delete** and **Edit** (members only, open outings
   only).
2. **Edit** opens the add-outing flow on **Review your changes**. Change the total to
   $12.00 on step 2, come back, and click **Save changes**: "Changes saved!" and the
   hub's balances move with it.
3. **Two friends at once.** Open Edit in two tabs, save in one, then save in the other.
   The second says **Someone changed this outing** and offers **Load the latest**: each
   edit names the revision it started from, so nobody silently overwrites anyone.
   Saving the very same change twice (a double-click) is harmless.
4. **Delete** asks first ("It leaves the group's balances"), then goes back to the hub
   with "Deleted Coffee". The row is kept but hidden, so a late retry of its original
   Save can't bring it back.
5. **Activity** now shows **Alex deleted Coffee**, **Alex edited Coffee** and **Alex
   added Coffee** on top. The deleted outing's lines have no link. Each line keeps the
   title it had at the time: a rename shows as "edited Tacos (now Late-night tacos)",
   and an old line never changes.

Once an outing is approved into a settle-up, Edit and Delete disappear, and the API
and the database both refuse a change (409). If someone edits an outing while you're
on the Approve screen, Approve says **"The outings changed since you opened this
screen. Review again."** instead of locking in amounts you never saw.

## 5. Settle up

1. Click **Settle up** (in the header). The Approve screen shows **6 requests to send**
   ("Each person gets one request in their inbox. Nothing is sent until you approve."),
   the 6 payments, and **Covers 2 outings**: "Once approved, these outings are locked
   and can't be changed."
2. Under **Demo: crash on a payment**, leave it on **Off** (section 7 uses it).
3. Click **Approve and send**.

**You should see** the status page fill in: each payment goes Pending → **✓
Delivered**, then **6 of 6 requests delivered**, **"Everyone's been asked! 🎉"** and a
burst of confetti. In demo mode, *Demo: what the sender printed* at the bottom shows
the sender's log, ending in `done: 6 payments completed`.

**The inbox tab** now says **Alex received 6 requests**, "Dedup: ON · 6 payment
requests". Each request appears once, with none marked DUPLICATE.

**Back on the hub:**

- The header has no balance line and no Settle up: nothing is open.
- Outings says **"Waiting on payments · 0 of 6 paid"**: "Paying happens outside the
  app. Whoever pays, or gets paid back, marks it paid here." Below it are the 6 open
  requests. Both outings are under **Settled outings** with a **Requests sent** badge.
- **History** lists the settle-up: "Requests sent · 6 requests · 0 paid".
- **Insights** now adds **Netting Hero**, the whole group: "netting saved 2 payments (8
  → 6) across 1 settle-up".

Open **Sushi night**: "Blair's share: $28.53" with a **requested** badge. Alex, who is
owed, has no badge. The outing is now locked.

> **Why not "All square" yet?** The app sends payment *requests*; actual money moves
> outside the app, so it never claims anyone has paid until someone says so (next).

**Clicking twice is safe.** Approve sends a key made when the screen opened. A
double-click, a refresh or a retried request with the same key returns the same
settle-up, so nobody is ever asked twice. `tests/test_settle_up.py` checks this.

### Mark as paid

Paying happens outside the app (cash, a payment app). The two people in a request,
the one who owes and the one being paid back, can record that it happened. This
follows `tests/fixtures/groups/group_two_outings_paid.json`:

1. Still on the Sushi crew hub as **Alex**: click **Mark paid** beside **Casey pays
   you** and **Gray pays you** (Alex received them).
2. Switch **Viewing as** to **Blair**: only Blair's own row has a button. Click
   **Mark paid**. Then switch to **Emery** and do the same.
3. Switch to **Gray**: Gray's request is paid, and Drew's and Finley's rows have **no
   button**, since Gray is neither side. (The API refuses it too: "Only Drew or Alex can
   mark this payment.")

**You should see** **"Waiting on payments · 4 of 6 paid"**, with only **Drew pays Alex
$21.22** and **Finley pays Alex $17.99** still listed. The status page shows **✓ Paid**
and "Marked paid by Blair" on each paid row, and "4 of 6 paid" at the top. **Undo**
on a paid row takes it back (either side can undo).

   **Copy for group chat** on the status page copies "Sushi crew settle-up: 4 of 6
   paid", the six requests with "(paid)" beside the paid ones, and "Still waiting on
   $39.21." The amounts are the ones the sender actually sent.

4. As **Drew**, then **Finley**, click **Mark paid** on your own row. The last one
   turns the card into **"All square"**, "Everyone's paid up.", with the confetti. It
   fires once: a refresh doesn't replay it. Home says **All square** for the Sushi crew,
   and Sushi night now says **"Everyone's paid"** with a **paid** badge beside each person.

**Clicking twice is safe here too.** *Mark paid* asks for an end state ("this request is
paid"), not an action, so a double click or a retried request lands in the same place:
one record, still showing whoever marked it first. Only **delivered** requests can be
marked; a request that's pending or not confirmed (section 7) can't. The Roommates
sample settle-ups stay "Sample, never sent" and have no button.

**Activity** has a line for the settle-up, **Alex settled up (6 requests)** (one line,
however many times Approve arrived), and one for each mark, saying which side
recorded it: **Blair marked $28.53 to Alex as paid** (the one who owed),
**Alex marked $7.16 from Casey as paid** (the one being paid back). An Undo is a line
too ("unmarked"), so the feed never claims something is paid when it isn't. A second
click on Mark paid adds nothing. `tests/fixtures/groups/group_activity.json` scripts
14 actions and the 9 lines they should produce.

---

## 6. Insights and awards: Roommates

Switch **Viewing as** to **Kai** → **Roommates**. This group is **seeded sample data**:
nine outings from September to November 2026, eight of them already settled in three
settle-ups that were written straight into the database. They never went through the
payment service, so they're not in the inbox.

- **Header**: "You owe $19.00 · 1 open outing" (Friendsgiving groceries, which Noor
  paid) and "4 payments settle everything".
- **History**: three entries labeled **Sample settle-up** with a **sample** badge.
  Opening one shows "Sample history for the demo: these requests were never sent to
  the payment service", and each payment is marked **Sample, never sent**.
- **Activity**: 12 sample lines in date order, each with a **sample** badge: each
  outing "added" by whoever paid it (**Noor added Friendsgiving groceries** on top),
  and the three settle-ups as **Settled up (4 requests)**, **(4 requests)** and
  **(3 requests)**, with no one named, since nobody really pressed Approve.
- **Insights**:
  - **Total spent $629.74** across 9 outings.
  - **Average tip 17.7%** on 3 tipped receipts, before discounts. Each tip is divided
    by the food before any discount: (17% + 18.1% + 18%) ÷ 3.
  - **Payments saved by netting: 16**, from 27 → 11 across 3 settle-ups. *Each
    settle-up* shows each one: 11 → 4, 11 → 4 and 5 → 3, each marked "sample".
  - **Who spent what**: Morgan $154.26, Lane $146.54, Noor $128.91, Quinn $101.70,
    Kai $98.33. That's each person's shares added up, and they sum to $629.74.
- **Awards** (amber badges; only shown once a group has 2 or more outings; a tie means
  co-winners, in alphabetical order):

  | Award | Winner | Why |
  |---|---|---|
  | 💳 Card Down | Kai | fronted 3 of 9 outings |
  | 🙌 Always There | Morgan | came to 9 of 9 outings |
  | 🍜 Big Appetite | Lane | $105.54 across 5 itemized receipts |
  | 🤝 Sharing Is Caring | Lane and Morgan | shared 8 items with others |
  | 🦸 Netting Hero | The whole group | netting saved 16 payments (27 → 11) across 3 settle-ups |

The hand-worked answers are in `tests/fixtures/groups/roommates_history.json`, and
`tests/test_insights.py` checks every one.

---

## 7. Breaking it on purpose

The point of the project: a payment request is sent **exactly once**, even if the
sender (`runner.py`) dies at the worst moment. That worst moment is **window C**: the
payment service has already recorded the request, but the sender dies before writing
down that it got an answer. When the sender restarts, its own records say "in
progress", and it can't tell whether the request arrived. So it always retries with
the **same idempotency key** it saved before sending, and the service, seeing a key it
already knows, returns the saved answer instead of recording a second request.

### a. A crash at a chosen payment

Still Viewing as **Kai** in Roommates: **Settle up** → under **Demo: crash on a
payment**, pick **2** → **Approve and send**.

**You should see:**

- Payment 1 (Kai pays Noor $19.00) **✓ Delivered**.
- Payment 2 (Lane pays Noor $14.00) **Not confirmed**.
- Payments 3 and 4 **Pending**.
- "Stopped on purpose (demo crash). Resume to finish sending."
- The sender's log ends with `CRASH_AT=after_effect on payment 2: exiting with code 7`.

The inbox already shows **Noor received 2 requests**: the service *did* record Lane's.

Click **Resume**:

- All 4 turn ✓ Delivered. The log says `resuming: payment 2 is IN_PROGRESS, retrying
  with stored token`.
- `data/service.log` has one line: `REPLAY key=…: returning saved response, no new
  payment request`.
- The inbox: **Noor received 4 requests**, Lane's $14.00 only once.

### b. A real kill from outside (`--demo-slow`)

The crash in (a) is built in: the sender kills itself on cue. To kill it from outside
instead, give yourself time:

```
Ctrl-C
.venv/bin/python app.py --demo-slow      # no --reset: keeps what you've done
```

`--demo-slow` makes the payment service wait 2 seconds after recording each request
before it answers, so a sender spends most of its time inside window C.

As **Alex**: **Weekend trip** → **Add an outing** → import **Outings even split** (6
receipts: dinners and rides). Click Next through to **Review and save**, then **Save
outing**. Then **Settle up** (3 requests, crash **Off**) → **Approve and send**, and
within about 4 seconds run this in a second terminal:

```
pkill -9 -f runner.py
```

**You should see:**

- Payment 1 delivered, then payment 2 **Not confirmed**, and "Sending was stopped from
  outside (signal 9). Resume to finish sending."
- `data/service.log` says `client gone before the response (request was recorded)`.
- **Resume**: one `REPLAY` line, all 3 delivered. Harper is asked for $29.21, Indy
  $8.04 and Jordan $29.20, each once.

`tests/test_unplanned_crash.py` runs this same kill-and-resume.

### c. The negative control: switch deduplication off

To prove the service's deduplication is what prevents the duplicate, run the same
crash against a service with it switched off (`service.py --no-dedup`):

```
.venv/bin/python -m pytest tests/test_crash.py -k without_dedup -v
```

The sender crashes in window C on payment 2 of 3 and retries correctly with the same
key, but the service records it again: **4** requests instead of 3, with Drew asked
twice. The test passes because it *expects* that duplicate.

Or watch it happen: `./demo.sh` (press Enter at each pause) runs a 6-payment sushi
bill twice.

- **Round 1, dedup on**: 6 requests and a `REPLAY` line.
- **Round 2, dedup off**: **7** requests, and Drew's two $9.22 rows are marked
  `<-- DUPLICATE`.

`./demo.sh` uses port 8765 and its own temporary files, so it doesn't touch the app's
data.

### d. Which log shows what

| File | Written by | Shows |
|---|---|---|
| `data/service.log` | the payment service | every request it receives; `REPLAY key=…` when it returns a saved answer; `client gone before the response (request was recorded)` under `--demo-slow` |
| `data/runs/settle-up-N.log` | the sender (`runner.py`), one per settle-up | `new run: 6 payments`, `payment 3/6: Drew owes Alex 2122 cents -> request_id 3`, `CRASH_AT=…`, `resuming: payment 2 is IN_PROGRESS, retrying with stored token`, `done: …`. The same lines appear at the bottom of the status page in `--demo` |
| `data/runs/settle-up-N.db` | the sender | its own record of each payment: PENDING → IN_PROGRESS (key saved) → COMPLETED |
| `data/runs/settle-up-N.json` | the app | the exact list of receipts handed to the sender, so Resume sends the same thing |

N is the settle-up's number, as in the status page URL `/settle-ups/N`. With
`--demo`, the three sample settle-ups are 1-3, so your Sushi crew one is 4. The
inbox (`/inbox`) is the independent witness: it reads the service's own database.

---

## 8. Running the tests

```
.venv/bin/python -m pytest -q
cd frontend
npm install
npm test
npm run check:phone
```

pytest takes about 30 seconds. `npm test` and `npm run check:phone` need Node, and
`check:phone` also needs Google Chrome.

`check:phone` starts its own app on ports 8100/8101 with a throwaway data folder, walks
every page at 375px (as a touch phone) and 1280px in your installed Google Chrome, and
fails on sideways scrolling, anything cut off, a tab bar that doesn't fit, a tap target
under 44px, Approve or Resume not pinned on a phone, or the wrong scan buttons. It
saves a screenshot of each page in `data/screenshots/` to look through.

The money is checked against hand-worked fixtures, never against the code's own
output:

| Fixture | What it pins down |
|---|---|
| `tests/fixtures/sushi_dinner.json` | the 7-person sushi bill in section 3: every share to the cent, and 6 payments |
| `tests/fixtures/simple_dinner.json` | a half-cent tie, broken alphabetically |
| `tests/fixtures/outings_even_split.json` | even splits rounded once across 6 receipts (section 7b) |
| `tests/fixtures/greedy_loses.json` | a case where the obvious greedy method needs 4 payments and the engine finds 3 |
| `tests/fixtures/groups/group_two_outings.json` | sushi + tacos together: the balances, the 6 netted payments, "instead of 8" |
| `tests/fixtures/groups/group_two_outings_paid.json` | that settle-up with 4 of 6 marked paid: who marked which, who's still open, the hub's words, then "All square" |
| `tests/fixtures/groups/group_two_outings_summary.json` | the copy-to-group-chat texts: the hub's, and the settle-up's at 4 of 6 paid and all paid |
| `tests/fixtures/groups/roommates_history.json` | the Roommates seed itself, plus every insight and award in section 6 |
| `tests/fixtures/groups/group_activity.json` | 14 scripted actions (retries, a double Approve, a repeated mark, a refused non-member) and the 9 Activity lines they give |

The tests that matter most:

- `tests/test_crash.py`: real process deaths in each crash window, plus the negative
  control.
- `tests/test_settle_up.py`: the whole app path, Approve → sender → service, with a
  window-C crash and Resume, and a double-submitted Approve.
- `tests/test_split.py`: the engine against the fixtures.
- `tests/test_membership.py`: non-members can't change a group.
- `tests/test_activity.py`: one Activity line per real change; repeats, refusals and a
  rolled-back change add none, and written lines can't be changed.

---

## 9. Limitations

- **Requests aren't payments.** The app asks people to pay; it never moves money or
  knows when someone has paid.
- **Items are split equally** among the people who shared them. There's no "had a
  little".
- **At most 10 people** in a group, because finding the true fewest payments gets
  exponentially slower with more people.
- **Only process crashes are handled.** Recovery relies on SQLite saving each write
  for good. Power loss, a corrupted disk or a deleted database file are out of scope.
- **Viewing as isn't login.** Anyone can pick any name. The membership check stops
  honest mistakes, not someone pretending to be a member.
- **Names are identities.** Two different people called Alex would be one person.
- **The inbox links don't open from a phone.** The payment service listens only on the
  Mac (`127.0.0.1`), so from a phone over Wi-Fi, open the inbox on the Mac.
