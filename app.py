"""App API: groups, people and outings over JSON (phase 2).

    python app.py                 # http://127.0.0.1:8000, data in data/
    python app.py --reset         # delete app.db, service.db and runs, reseed
    python app.py --demo          # also show the "crash on payment K" control
    python app.py --public-demo   # a public demo: banner, no scanning, waitress (P4)
    python app.py --product       # the product server: accounts required (P5)
    FIREBASE_PROJECT_ID=... python app.py   # accounts mode: Firebase ID tokens (X2)

`python app.py` also starts the mock payment service (service.py) as a
subprocess, on port 8001 by default, and stops it on exit: one command runs
the whole demo. Settle-ups run runner.py against it (see settleup.py).

The app never computes shares, balances or payments: it builds split.py's
event format from what people typed and asks split.py. Amounts are integer
cents in and out.
"""

import argparse
import atexit
import hashlib
import json
import os
import secrets
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date as Date, datetime, timedelta, timezone
from pathlib import Path

from flask import Flask, g, jsonify, request, send_from_directory
from werkzeug.exceptions import RequestEntityTooLarge

import accounts
import activity
import insights
import scan
import scanners
import settleup
import split
import store
import summary

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "tests" / "fixtures"   # decision 64: samples are the hand-checked fixtures
DEMO_HISTORY = FIXTURES / "groups" / "roommates_history.json"   # X1, --demo only
DIST = ROOT / "frontend" / "dist"        # the built React app (decision 46)
MAX_MEMBERS = split.MAX_PEOPLE           # a group settles up as one event (decision 50)

OUTING_KEYS = {"title", "receipts"}
OUTING_OPTIONAL = {"date", "client_key"}
EDIT_OPTIONAL = {"date", "base_revision"}   # S-C: an edit, PUT /api/outings/<id>
LOCKED = "This outing is part of a settle-up and can't be changed."
ITEMIZED_KEYS = {"label", "payer_id", "kind", "items", "tax_cents", "tip_cents"}
EVEN_KEYS = {"label", "payer_id", "kind", "total_cents", "split_evenly_among"}
RECEIPT_OPTIONAL = {"printed_total_cents"}
ITEM_KEYS = {"name", "price_cents", "shared_by"}
TOTAL_ITEMIZED_KEYS = {"kind", "items", "tax_cents", "tip_cents"}
TOTAL_EVEN_KEYS = {"kind", "total_cents"}
TOTAL_ITEM_KEYS = {"name", "price_cents"}
MAX_PHOTO_BYTES = 10 * 1024 * 1024
PUBLIC_DEMO_MAX_BODY = 256 * 1024   # P4: a public demo takes no photos; outings are a few KB
INBOX_TIMEOUT = 2                   # seconds; the inbox page refreshes every 2 s anyway
INVITE_DAYS = 7                     # X2: an invite link works for a week
NAME_MAX = 40

# X2 part 1: what each route needs in accounts mode, by endpoint (the view
# function's name). Checked before the view runs, so no body is read and
# nothing is written for a caller who may not use the route. A route missing
# from this table answers 500 in accounts mode (fail closed), and
# tests/test_accounts.py fails on it.
#   public       no sign-in (/api/config; the frontend's files)
#   off          404 in accounts mode (the mock inbox shows every group)
#   token        a verified Firebase ID token
#   person       a token whose account has finished signing up (POST /api/me)
#   self         person, and the URL's person_id is the caller
#   group, outing, settle_up, saved_split, sample
#                person, and a member of the group the URL names (through the
#                outing, settle-up or saved split it names; sample: ?group_id=).
#                Anything else, existing or not, is the same 404.
ROUTE_ACCESS = {
    "config": "public", "frontend": "public", "inbox": "off",
    "me": "token", "create_me": "token", "people": "token", "groups": "token",
    "samples": "token", "receipt_total": "token", "scan_available": "token",
    "invite_info": "token",
    "create_group": "person", "scan_receipt": "person", "accept_invite": "person",
    "person_groups": "self", "person_requests": "self",
    "group": "group", "balances": "group", "group_insights": "group",
    "group_activity": "group", "invite": "group", "preview": "group",
    "create_outing": "group", "list_saved_splits": "group", "create_saved_split": "group",
    "group_summary": "group", "create_settle_up": "group", "create_invite": "group",
    "sample": "sample",
    "get_outing": "outing", "outing_for_edit": "outing", "edit_outing": "outing",
    "delete_outing": "outing",
    "get_settle_up": "settle_up", "settle_up_summary_text": "settle_up", "resume": "settle_up",
    "mark_paid": "settle_up", "unmark_paid": "settle_up",
    "delete_saved_split": "saved_split",
}
NOT_FOUND = {"group": "No such group", "sample": "No such group", "outing": "No such outing",
             "settle_up": "No such settle-up", "saved_split": "No such saved split"}


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def create_app(db_path, dist_dir=DIST, *, service_url=None, demo=False, data_dir=None,
               scanner=None, inbox_through_app=False, public_demo=False, verifier=None,
               web_config=None, product=False):
    """service_url: the mock payment service settle-ups send to (None: Settle up
    answers 503). demo: allow the crash control (decision 55). data_dir: where
    each settle-up's run database, event file and log go (default: next to
    app.db). scanner: a backend from scanners.py (None: no receipt scanning).
    inbox_through_app: inbox links name the app's own /inbox proxy instead of
    the service's address (P4; `python app.py` always does). public_demo: the
    P4 public demo: a banner, no scanning, a small request body limit; implies
    demo. verifier: accounts mode (X2), a function token -> {"uid", "email",
    "name"} (accounts.firebase_verifier, or a fake in tests); None is
    Viewing-as mode. Never together with a demo mode. web_config: accounts
    mode only, what /api/config tells the browser to start Firebase Auth with
    (accounts.web_config; X2 part 2). product: the P5 product server: no
    scanning and a small request body limit, like the public demo, but with no
    demo features (decision 178)."""
    dist_dir = Path(dist_dir)
    data_dir = Path(data_dir) if data_dir else Path(db_path).parent
    demo = demo or public_demo
    if verifier is not None and demo:
        raise ValueError("accounts mode is off in demo modes")
    accounts_mode = verifier is not None
    app = Flask(__name__, static_folder=None)
    app.json.sort_keys = False
    store.init_db(db_path, seed_people=not accounts_mode)
    if public_demo or product:
        scanner = None   # photos from strangers never reach a scanner (decision 113)
        app.config["MAX_CONTENT_LENGTH"] = PUBLIC_DEMO_MAX_BODY
        too_big = ("That request is too big for this demo." if public_demo
                   else "That request is too big.")

        @app.errorhandler(413)
        def too_large(_error):
            return jsonify(error=too_big), 413
    if not service_url or accounts_mode:
        inbox_url = None   # X2: no inbox in accounts mode
    elif inbox_through_app:
        inbox_url = "/inbox"
    else:
        inbox_url = service_url.rstrip("/") + "/inbox"

    def record_exit(settle_up_id, exit_code):
        conn = store.connect(db_path)
        try:
            store.record_exit(conn, settle_up_id, exit_code)
        finally:
            conn.close()

    runners = settleup.RunnerPool(record_exit)
    app.runners = runners   # tests wait on it

    def start_runner(row, crash_on_step=None):
        """Start runner.py for a settle-up. False if one is already running.

        The event file is rewritten from the copy in app.db every time, so a
        Resume hands the runner exactly what the first start did. os.replace
        swaps the whole file at once, so a runner reading it never sees half.
        """
        run_db = data_dir / row["run_db"]
        run_db.parent.mkdir(parents=True, exist_ok=True)
        event_file = run_db.with_suffix(".json")
        tmp = run_db.with_suffix(".json.tmp")
        tmp.write_text(row["event_json"])
        os.replace(tmp, event_file)
        return runners.start(row["id"],
                             settleup.runner_args(run_db, event_file, service_url),
                             settleup.runner_env(crash_on_step),
                             run_db.with_suffix(".log"))

    def refreshed(conn, row):
        """(row, running, steps), marking the settle-up completed if its run
        database shows every payment delivered and no runner is running.

        Completion normally comes from the runner's exit code, but the app could
        have stopped before writing it down. The run database is the truth, so
        a status read repairs it. A run with zero payments never gets steps, so
        it counts as done once no runner is running.
        """
        running = runners.running(row["id"])
        steps = settleup.read_steps(data_dir / row["run_db"])
        delivered = (len(steps) == row["payment_count"]
                     and all(s["status"] == "COMPLETED" for s in steps))
        if row["completed_at"] is None and not running and delivered:
            with store.transaction(conn):
                store.mark_completed(conn, row["id"])
            row = store.get_settle_up(conn, row["id"])
        return row, running, steps

    def settle_up_view(conn, row):
        row, running, steps = refreshed(conn, row)
        return build_settle_up_view(conn, row, running, steps, demo, inbox_url,
                                    data_dir / row["run_db"])

    def payment_progress(conn, group_id):
        """S-A (decisions 109, 110): the requests the group's finished, live
        settle-ups sent, how many are marked paid, and the ones still open
        (oldest settle-up first, then step order). Seeded samples are left
        out: they were never sent and can't be marked. No money math: the
        open list copies each step's amount from the runner's database."""
        ids = {p["name"]: p["id"] for p in store.list_people(conn)}
        sent, paid, unpaid = 0, 0, []
        for row in reversed(store.group_settle_ups(conn, group_id)):
            if not row["completed_at"] or row["seeded"]:
                continue
            marks = store.payment_marks(conn, row["id"])
            sent += row["payment_count"]
            paid += len(marks)
            for s in settleup.read_steps(data_dir / row["run_db"]):
                if s["position"] not in marks:
                    unpaid.append({"settle_up_id": row["id"], "position": s["position"],
                                   "payer": {"id": ids.get(s["payer"]), "name": s["payer"]},
                                   "payee": {"id": ids.get(s["payee"]), "name": s["payee"]},
                                   "amount_cents": s["amount_cents"]})
        return {"requests_sent_count": sent, "paid_count": paid, "unpaid_payments": unpaid}

    def set_paid(settle_up_id, position, paid):
        """Mark (paid=True) or unmark a payment (decisions 106-108). The URL
        names the end state, so a repeat lands in the same state: a double
        click or a retried request changes nothing more. Every check runs
        under the write lock, and a refusal writes nothing."""
        conn = db()
        row = require_settle_up(conn, settle_up_id)
        viewer = require_member(conn, row["group_id"])
        with store.transaction(conn):
            if row["seeded"]:
                raise ApiError("Sample settle-ups can't be marked paid.", 409)
            steps = settleup.read_steps(data_dir / row["run_db"])
            step = next((s for s in steps if s["position"] == position), None)
            if step is None and not 1 <= position <= row["payment_count"]:
                raise ApiError("No such payment", 404)
            if step is not None:
                ids = {p["name"]: p["id"] for p in store.list_people(conn)}
                if viewer not in (ids.get(step["payer"]), ids.get(step["payee"])):
                    raise ApiError(f"Only {step['payer']} or {step['payee']}"
                                   " can mark this payment.", 403)
            if step is None or step["status"] != "COMPLETED":
                raise ApiError("Only delivered requests can be marked paid.", 409)
            if paid:
                changed = store.mark_paid(conn, settle_up_id, position, viewer)
            else:
                changed = store.unmark_paid(conn, settle_up_id, position)
            if changed:
                # Decision 134: only a real change is an entry. The amount is
                # the one the runner sent, copied, never recomputed.
                store.add_activity(conn, row["group_id"], viewer,
                                   "marked_paid" if paid else "unmarked_paid",
                                   settle_up_id=settle_up_id,
                                   amount_cents=step["amount_cents"],
                                   payer_id=ids[step["payer"]], payee_id=ids[step["payee"]])
        return jsonify(settle_up_view(conn, store.get_settle_up(conn, settle_up_id)))

    def settle_up_summary(conn, row):
        row, running, _steps = refreshed(conn, row)
        return {"id": row["id"], "created_at": row["created_at"],
                "completed_at": row["completed_at"], "payment_count": row["payment_count"],
                "state": settle_up_state(row, running), "seeded": bool(row["seeded"]),
                "paid_count": len(store.payment_marks(conn, row["id"]))}

    def db():
        if "db" not in g:
            g.db = store.connect(db_path)
        return g.db

    @app.before_request
    def authenticate():
        """Accounts mode (X2): who is calling, and may they use this route.
        Viewing-as mode: nothing here; X-Viewer-Id works as before."""
        if not accounts_mode or request.endpoint is None:
            return None   # an unmatched URL or method: the 404/405 handlers answer
        g.accounts_mode = True
        g.viewer = None
        access = ROUTE_ACCESS.get(request.endpoint)
        if request.endpoint == "frontend" and request.path.startswith("/api"):
            access = "token"   # an unknown /api path: sign in first, then 404
        if access is None:
            return jsonify(error="This route isn't open in accounts mode."), 500
        if access == "public":
            return None
        if access == "off":
            return jsonify(error="Not found"), 404
        token = accounts.bearer_token(request.headers.get("Authorization"))
        unauthorized = {"WWW-Authenticate": "Bearer"}
        if token is None:
            return jsonify(error="Sign in first."), 401, unauthorized
        try:
            g.account = verifier(token)
        except accounts.InvalidToken:
            return (jsonify(error="Your sign-in isn't valid or has expired. Sign in again."),
                    401, unauthorized)
        except accounts.VerifierUnavailable:
            return jsonify(error="Sign-ins can't be checked right now. Try again soon."), 503
        conn = db()
        person = store.person_for_uid(conn, g.account["uid"])
        g.viewer = person and person["id"]
        if access == "token":
            return None
        if g.viewer is None and access == "person":
            return jsonify(error="Finish signing up first."), 403
        args = request.view_args or {}
        if access == "self":
            if args["person_id"] != g.viewer:
                return jsonify(error="No such person"), 404
            return None
        if access == "person":
            return None
        if access == "group":
            access_group = args["group_id"]
        elif access == "sample":
            access_group = request.args.get("group_id", type=int)
            if access_group is None:
                return None   # the view answers 400 "group_id is required"
        elif access == "outing":
            row = store.outing_row(conn, args["outing_id"])
            access_group = row and row["group_id"]
        elif access == "settle_up":
            row = store.get_settle_up(conn, args["settle_up_id"])
            access_group = row and row["group_id"]
        elif access == "saved_split":
            row = store.saved_split(conn, args["saved_split_id"])
            access_group = row["group_id"] if row else request.args.get("group_id", type=int)
        if g.viewer is None or access_group is None \
                or not store.is_member(conn, access_group, g.viewer):
            return jsonify(error=NOT_FOUND[access]), 404
        return None

    @app.teardown_appcontext
    def close_db(_error):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    @app.errorhandler(ApiError)
    def api_error(error):
        return jsonify(error=error.message), error.status

    @app.errorhandler(sqlite3.IntegrityError)
    def integrity_error(error):
        """Decision 52's triggers are the last line: if an edit or delete of a
        locked outing ever got past the app's own check, the database refuses
        it and the whole transaction is rolled back."""
        if str(error) == "outing is locked":
            return jsonify(error=LOCKED), 409
        raise error

    @app.errorhandler(404)
    def not_found(_error):
        return jsonify(error="Not found"), 404

    @app.errorhandler(405)
    def not_allowed(_error):
        return jsonify(error="Method not allowed"), 405

    # --- people and groups ---------------------------------------------------

    @app.get("/api/people")
    def people():
        conn = db()
        everyone = store.list_people(conn)
        if accounts_mode:
            # X2: the caller and the people they share a group with.
            visible = store.visible_person_ids(conn, g.viewer) if g.viewer else set()
            everyone = [p for p in everyone if p["id"] in visible]
        return jsonify(everyone)

    @app.get("/api/groups")
    def groups():
        conn = db()
        if accounts_mode:
            return jsonify(store.groups_for_person(conn, g.viewer) if g.viewer else [])
        return jsonify(store.list_groups(conn))

    # --- accounts (X2 part 1; accounts mode only) ------------------------------

    def accounts_only():
        if not accounts_mode:
            raise ApiError("Not found", 404)

    @app.get("/api/me")
    def me():
        """The caller's person, or 404 until they finish signing up."""
        accounts_only()
        person = store.person_for_uid(db(), g.account["uid"])
        if person is None:
            return jsonify(error="Finish signing up: pick the name your friends will see.",
                           suggested_name=g.account.get("name")), 404
        return jsonify(person)

    @app.post("/api/me")
    def create_me():
        """Finish signing up: make the caller's person, with the name friends
        see. A repeat returns the same person (200) and ignores the name: names
        are identities in a split, so renaming is not part of signing up."""
        accounts_only()
        body = json_body()
        check_keys(body, {"name"}, set(), "me")
        name = text(body["name"], "name")
        if len(name) > NAME_MAX:
            raise ApiError(f"Keep the name to {NAME_MAX} characters or fewer")
        conn = db()
        with store.transaction(conn):
            person = store.person_for_uid(conn, g.account["uid"])
            if person:
                return jsonify(person), 200
            if store.person_id(conn, name) is not None:
                raise ApiError(f"Someone already uses the name {name}. Try adding an initial.",
                               409)
            store.insert_account_person(conn, name, g.account["uid"])
        return jsonify(store.person_for_uid(conn, g.account["uid"])), 201

    def live_invite(conn, token):
        """The invite a link's token names, if it hasn't expired."""
        found = store.invite_for_hash(conn, token_hash(token))
        if found is None or datetime.fromisoformat(found["expires_at"]) <= \
                datetime.now(timezone.utc):
            raise ApiError("This invite link isn't valid or has expired.", 404)
        return found

    @app.post("/api/groups/<int:group_id>/invites")
    def create_invite(group_id):
        """A member makes a link anyone signed in can use to join, for a week.
        Each call makes a new link; only its hash is stored."""
        accounts_only()
        conn = db()
        viewer = require_member(conn, group_id)
        token = secrets.token_urlsafe(32)
        expires_at = (datetime.now(timezone.utc) + timedelta(days=INVITE_DAYS)) \
            .isoformat(timespec="seconds")
        with store.transaction(conn):
            store.insert_invite(conn, group_id, token_hash(token), viewer, expires_at)
        return jsonify({"token": token, "path": f"/join/{token}", "group_id": group_id,
                        "expires_at": expires_at}), 201

    @app.get("/api/invites/<token>")
    def invite_info(token):
        """What a link joins, so the page can ask "Join Sushi crew?"."""
        accounts_only()
        conn = db()
        found = live_invite(conn, token)
        group = store.get_group(conn, found["group_id"])
        member = g.viewer is not None and store.is_member(conn, group["id"], g.viewer)
        return jsonify({"group": group, "member_count": len(store.group_members(conn, group["id"])),
                        "expires_at": found["expires_at"], "already_member": member})

    @app.post("/api/invites/<token>/accept")
    def accept_invite(token):
        """Join the group. Accepting again changes nothing (200, joined false)."""
        accounts_only()
        conn = db()
        viewer = require_viewer(conn)
        with store.transaction(conn):
            group_id = live_invite(conn, token)["group_id"]
            joined = not store.is_member(conn, group_id, viewer)
            if joined:
                if len(store.group_members(conn, group_id)) >= MAX_MEMBERS:
                    raise ApiError(f"This group is full ({MAX_MEMBERS} people).", 409)
                store.add_members(conn, group_id, [viewer])
                store.add_activity(conn, group_id, viewer, "member_added", person_id=viewer)
        return jsonify({"joined": joined, "group": group_detail(conn, group_id)})

    @app.post("/api/groups")
    def create_group():
        body = json_body()
        check_keys(body, {"name", "member_ids"}, set(), "group")
        name = text(body["name"], "name")
        ids = person_ids(db(), body["member_ids"], "member_ids")
        if not ids:
            raise ApiError("A group needs at least one member")
        if len(ids) > MAX_MEMBERS:
            raise ApiError(f"A group can have at most {MAX_MEMBERS} people")
        conn = db()
        if require_viewer(conn) not in ids:
            raise ApiError("Include yourself in the group.", 403)
        with store.transaction(conn):
            group_id = store.insert_group(conn, name, ids)
        return jsonify(group_detail(conn, group_id)), 201

    @app.get("/api/groups/<int:group_id>")
    def group(group_id):
        return jsonify(group_detail(db(), group_id))

    @app.get("/api/groups/<int:group_id>/balances")
    def balances(group_id):
        conn = db()
        view = group_balances(conn, group_id)
        history = [settle_up_summary(conn, row) for row in store.group_settle_ups(conn, group_id)]
        view["unfinished_settle_up"] = next(
            (s for s in history if s["state"] != "completed"), None)
        view["settle_ups"] = history
        view.update(payment_progress(conn, group_id))
        return jsonify(view)

    @app.get("/api/groups/<int:group_id>/insights")
    def group_insights(group_id):
        """X1: totals, tips, payments saved by netting, and awards. Read-only."""
        conn = db()
        result = insights.compute(group_history(conn, group_id))
        ids = {p["name"]: p["id"] for p in store.list_people(conn)}
        for person in result["people"]:
            person["id"] = ids[person["name"]]
        for award in result["awards"]:
            award["winners"] = [{"id": ids[name], "name": name} for name in award["winners"]]
        return jsonify(result)

    @app.get("/api/groups/<int:group_id>/activity")
    def group_activity(group_id):
        """S-D (decision 135): the group's feed, newest first. Read-only. The
        text comes from activity.py; links are left out for a deleted outing."""
        conn = db()
        require_group(conn, group_id)
        people = {p["id"]: p for p in store.list_people(conn)}
        names = {pid: p["name"] for pid, p in people.items()}
        result = []
        for entry in store.group_activity(conn, group_id):
            outing_id = entry["outing_id"]
            if outing_id is not None and store.outing_row(conn, outing_id)["deleted_at"]:
                outing_id = None
            actor = entry["actor_id"]
            result.append({"id": entry["id"], "kind": entry["kind"],
                           "text": activity.entry_text(entry, names),
                           "actor": people[actor] if actor is not None else None,
                           "created_at": entry["created_at"], "seeded": bool(entry["seeded"]),
                           "outing_id": outing_id, "settle_up_id": entry["settle_up_id"]})
        return jsonify(result)

    @app.get("/api/people/<int:person_id>/groups")
    def person_groups(person_id):
        """Home (decision 77): the viewer's groups, each with their net balance."""
        conn = db()
        if not store.existing_person_ids(conn, [person_id]):
            raise ApiError("No such person", 404)
        result = []
        for g in store.groups_for_person(conn, person_id):
            view = group_balances(conn, g["id"])
            mine = next(p for p in view["people"] if p["id"] == person_id)
            unfinished = store.unfinished_settle_up(conn, g["id"])
            # Decisions 87, 109: requests sent by finished, live settle-ups, and
            # how many were marked paid. Paying happens outside the app, so Home
            # says "Waiting on payments" until every one is marked.
            progress = payment_progress(conn, g["id"])
            result.append({"id": g["id"], "name": g["name"],
                           "members": store.group_members(conn, g["id"]),
                           "outing_count": g["outing_count"],
                           "unsettled_outing_count": view["unsettled_outing_count"],
                           "unfinished_settle_up_id": unfinished and unfinished["id"],
                           "requests_sent_count": progress["requests_sent_count"],
                           "paid_count": progress["paid_count"],
                           "balance_cents": mine["balance_cents"]})
        return jsonify(result)

    @app.get("/api/people/<int:person_id>/requests")
    def person_requests(person_id):
        """P5 (decision 181): "Requests to you", the delivered payment requests
        where this person is the payer (owes), across their groups, newest
        settle-up first, then position. Seeded samples were never sent, so
        they're left out. Delivered means the runner's step is COMPLETED, the
        same source as the status page, so the app never reads the service's
        database. Amounts are copied from the stored step: no money math."""
        conn = db()
        people = {p["id"]: p["name"] for p in store.list_people(conn)}
        if person_id not in people:
            raise ApiError("No such person", 404)
        ids = {name: pid for pid, name in people.items()}
        result = []
        for group in store.groups_for_person(conn, person_id):
            for row in store.group_settle_ups(conn, group["id"]):
                if row["seeded"]:
                    continue
                marks = store.payment_marks(conn, row["id"])
                for s in settleup.read_steps(data_dir / row["run_db"]):
                    if s["payer"] != people[person_id] or s["status"] != "COMPLETED":
                        continue
                    result.append({
                        "group": {"id": group["id"], "name": group["name"]},
                        "payee": {"id": ids.get(s["payee"]), "name": s["payee"]},
                        "amount_cents": s["amount_cents"], "settle_up_id": row["id"],
                        "position": s["position"], "created_at": row["created_at"],
                        "paid": s["position"] in marks})
        result.sort(key=lambda r: (-r["settle_up_id"], r["position"]))
        return jsonify(result)

    @app.post("/api/groups/<int:group_id>/members")
    def invite(group_id):
        body = json_body()
        check_keys(body, {"person_ids"}, set(), "invite")
        conn = db()
        ids = person_ids(conn, body["person_ids"], "person_ids")
        viewer = require_member(conn, group_id)
        with store.transaction(conn):
            require_group(conn, group_id)
            current = {m["id"] for m in store.group_members(conn, group_id)}
            if len(current | set(ids)) > MAX_MEMBERS:
                raise ApiError(f"A group can have at most {MAX_MEMBERS} people")
            for person in store.add_members(conn, group_id, ids):
                store.add_activity(conn, group_id, viewer, "member_added", person_id=person)
        return jsonify(group_detail(conn, group_id))

    # --- sample receipts -----------------------------------------------------

    @app.get("/api/samples")
    def samples():
        result = []
        for path in sorted(FIXTURES.glob("*.json")):
            fixture = json.loads(path.read_text())
            event = fixture["input"]
            result.append({
                "key": path.stem,
                "description": fixture.get("description", ""),
                "receipt_count": len(event["receipts"]),
                "people": sorted(event_people(event)),
            })
        return jsonify(result)

    @app.get("/api/samples/<key>")
    def sample(key):
        path = FIXTURES / f"{key}.json"
        if path.parent != FIXTURES or not path.is_file():
            raise ApiError("No such sample", 404)
        group_id = request.args.get("group_id", type=int)
        if group_id is None:
            raise ApiError("group_id is required")
        conn = db()
        require_group(conn, group_id)
        ids = {m["name"]: m["id"] for m in store.group_members(conn, group_id)}
        event = json.loads(path.read_text())["input"]
        missing = sorted(event_people(event) - set(ids))
        if missing:
            raise ApiError(f"This sample includes {', '.join(missing)}, who "
                           f"{'is' if len(missing) == 1 else 'are'} not in this group")
        return jsonify({"title": event.get("description", key),
                        "receipts": [sample_receipt(r, ids) for r in event["receipts"]]})

    # --- outings -------------------------------------------------------------

    @app.post("/api/groups/<int:group_id>/outings/preview")
    def preview(group_id):
        """The full outing view for a draft. Writes nothing."""
        conn = db()
        outing, names = checked_outing(conn, group_id, json_body())
        return jsonify(outing_view(outing, names, draft_receipt_ids(outing)))

    @app.post("/api/groups/<int:group_id>/outings")
    def create_outing(group_id):
        conn = db()
        body = json_body()
        outing, _names = checked_outing(conn, group_id, body)
        viewer = require_member(conn, group_id)
        client_key = body.get("client_key")
        client_body = None
        if client_key is not None:
            text(client_key, "client_key")
            client_body = canonical({"group_id": group_id,
                                     **{k: v for k, v in body.items() if k != "client_key"}})
        # Decision 59: one Save, at most one outing. The check and the insert
        # happen under one write lock, so two copies of the same request can't
        # both see "no outing yet". A key reused for a different request is
        # refused, like the service does for a reused token (decision 3).
        with store.transaction(conn):
            existing = client_key and store.outing_for_key(conn, client_key)
            if existing and existing[2]:
                # Decision 126: a late retry of the Save that made a since-deleted
                # outing must not bring it back.
                raise ApiError("This outing was deleted.", 409)
            if existing and existing[1] != client_body:
                raise ApiError("This client_key was already used for a different outing", 422)
            if existing:
                outing_id, status = existing[0], 200
            else:
                outing_id = store.insert_outing(conn, group_id, outing, client_key, client_body)
                store.add_activity(conn, group_id, viewer, "outing_added",
                                   outing_id=outing_id, title=outing["title"])
                status = 201
        return jsonify(saved_outing_view(conn, outing_id)), status

    @app.get("/api/outings/<int:outing_id>")
    def get_outing(outing_id):
        return jsonify(saved_outing_view(db(), outing_id))

    @app.get("/api/outings/<int:outing_id>/edit")
    def outing_for_edit(outing_id):
        """S-C: an outing as the body PUT takes (person ids), with the revision
        the edit must name. The add-outing flow loads it like a sample."""
        conn = db()
        outing = require_outing(conn, outing_id)
        locked = store.settle_up_of_outing(conn, outing_id) is not None
        receipts = []
        for r in outing["receipts"]:
            r = {k: v for k, v in r.items() if k != "id"}
            receipts.append(r)
        body = {"title": outing["title"], "receipts": receipts}
        if outing["date"]:
            body["date"] = outing["date"]
        return jsonify({"id": outing_id, "group_id": outing["group_id"],
                        "revision": outing["revision"], "locked": locked, "body": body})

    @app.put("/api/outings/<int:outing_id>")
    def edit_outing(outing_id):
        """S-C (decisions 123, 124): replace an open outing's title, date and
        receipts. base_revision is the revision the editor loaded. A stale one
        is refused, unless the outing already is exactly this body: then it is
        a repeat of an edit that went through (a double-click, a retry), and
        nothing changes."""
        conn = db()
        body = json_body()
        check_keys(body, OUTING_KEYS | {"base_revision"}, EDIT_OPTIONAL, "outing")
        if not is_id(body["base_revision"]):
            raise ApiError("base_revision must be a positive integer")
        current = require_outing(conn, outing_id)
        group_id = current["group_id"]
        outing, _names = checked_outing(
            conn, group_id, {k: v for k, v in body.items() if k != "base_revision"})
        viewer = require_member(conn, group_id)
        with store.transaction(conn):
            current = require_outing(conn, outing_id)   # again, under the write lock
            if store.settle_up_of_outing(conn, outing_id):
                raise ApiError(LOCKED, 409)
            if outing_content(current) != outing_content(outing):
                if current["revision"] != body["base_revision"]:
                    raise ApiError("Someone changed this outing. Review again.", 409)
                store.replace_outing(conn, outing_id, outing)
                renamed = current["title"] != outing["title"]
                store.add_activity(conn, group_id, viewer, "outing_edited",
                                   outing_id=outing_id, title=outing["title"],
                                   old_title=current["title"] if renamed else None)
        return jsonify(saved_outing_view(conn, outing_id))

    @app.delete("/api/outings/<int:outing_id>")
    def delete_outing(outing_id):
        """S-C (decision 126): soft delete an open outing. The URL names the end
        state, so a repeat finds it already deleted and answers the same."""
        conn = db()
        row = store.outing_row(conn, outing_id)
        if row is None:
            raise ApiError("No such outing", 404)
        viewer = require_member(conn, row["group_id"])
        with store.transaction(conn):
            if store.settle_up_of_outing(conn, outing_id):
                raise ApiError(LOCKED, 409)
            if store.delete_outing(conn, outing_id):
                store.add_activity(conn, row["group_id"], viewer, "outing_deleted",
                                   outing_id=outing_id, title=row["title"])
        return jsonify({"id": outing_id, "group_id": row["group_id"], "deleted": True})

    # --- saved splits (S-C) --------------------------------------------------

    @app.get("/api/groups/<int:group_id>/saved-splits")
    def list_saved_splits(group_id):
        conn = db()
        require_group(conn, group_id)
        return jsonify(store.saved_splits(conn, group_id))

    @app.post("/api/groups/<int:group_id>/saved-splits")
    def create_saved_split(group_id):
        """Decisions 127, 128: a named set of members. Saving the same name with
        the same people again returns the one already saved (200), so a
        double-click makes one; the same name with other people is refused."""
        conn = db()
        body = json_body()
        check_keys(body, {"name", "person_ids"}, set(), "saved split")
        name = text(body["name"], "name")
        if len(name) > 40:
            raise ApiError("Keep the name to 40 characters or fewer")
        ids = sorted(person_ids(conn, body["person_ids"], "person_ids"))
        if len(ids) < 2:
            raise ApiError("A saved split needs at least 2 people")
        viewer = require_member(conn, group_id)
        members = {m["id"] for m in store.group_members(conn, group_id)}
        if set(ids) - members:
            raise ApiError("Everyone in a saved split must be in this group")
        with store.transaction(conn):
            existing = store.saved_split_named(conn, group_id, name)
            if existing and existing["person_ids"] != ids:
                raise ApiError("A saved split with this name already exists", 409)
            status = 200 if existing else 201
            if not existing:
                store.insert_saved_split(conn, group_id, name, ids, viewer)
        return jsonify(store.saved_split_named(conn, group_id, name)), status

    @app.delete("/api/saved-splits/<int:saved_split_id>")
    def delete_saved_split(saved_split_id):
        """The browser names the group in the query (?group_id=), so a repeat,
        which finds nothing left, can still check membership and answer the
        same (200). A saved split of another group is 404."""
        conn = db()
        asked = request.args.get("group_id", type=int)
        row = store.saved_split(conn, saved_split_id)
        group_id = row["group_id"] if row else asked
        if group_id is None or (asked is not None and asked != group_id):
            raise ApiError("No such saved split", 404)
        require_member(conn, group_id)
        with store.transaction(conn):
            store.delete_saved_split(conn, saved_split_id)
        return jsonify({"id": saved_split_id, "deleted": True})

    # --- copy-to-group-chat summaries (S-C) ----------------------------------

    @app.get("/api/groups/<int:group_id>/summary")
    def group_summary(group_id):
        """Decision 130: the open outings and the settle-up preview as text.
        Every amount is one split.py already produced (the hub's own view)."""
        conn = db()
        view = group_balances(conn, group_id)
        names = {p["id"]: p["name"] for p in store.list_people(conn)}
        outings = []
        for outing_id in store.unsettled_outing_ids(conn, group_id):
            outing = store.load_outing(conn, outing_id)
            o = outing_view(outing, names, draft_receipt_ids(outing))
            outings.append({"title": o["title"], "total_cents": o["total_cents"],
                            "payers": sorted({r["payer"]["name"] for r in o["receipts"]})})
        payments = [(p["payer"]["name"], p["payee"]["name"], p["amount_cents"])
                    for p in view["payments"]]
        return jsonify({"text": summary.hub_text(view["group"]["name"], outings, payments)})

    @app.get("/api/settle-ups/<int:settle_up_id>/summary")
    def settle_up_summary_text(settle_up_id):
        """Decision 130: a settle-up's requests and which are marked paid. The
        amounts are the runner's own steps (what was actually sent)."""
        conn = db()
        row, _running, steps = refreshed(conn, require_settle_up(conn, settle_up_id))
        if row["seeded"]:
            raise ApiError("Sample settle-ups were never sent, so there's nothing to share.", 409)
        group = store.get_group(conn, row["group_id"])
        payments = [(s["payer"], s["payee"], s["amount_cents"])
                    for s in sorted(steps, key=lambda s: s["position"])]
        marks = store.payment_marks(conn, settle_up_id)
        paid = [s["position"] in marks for s in sorted(steps, key=lambda s: s["position"])]
        return jsonify({"text": summary.settle_up_text(
            group["name"], payments, paid, sending=row["completed_at"] is None)})

    @app.post("/api/receipt-total")
    def receipt_total():
        """One receipt's total before anyone is tapped (decision 66). Step 3
        checks it against the printed total; preview needs sharers, this doesn't."""
        receipt, printed = checked_amounts(json_body())
        computed = split.receipt_total(receipt)
        return jsonify({"computed_total_cents": computed,
                        "printed_total_cents": printed,
                        "matches_printed": None if printed is None else printed == computed})

    # --- scanning a receipt (X3) ---------------------------------------------

    @app.get("/api/scan")
    def scan_available():
        return jsonify({"scanner": scanner.name if scanner else None})

    @app.post("/api/scan")
    def scan_receipt():
        """A photo in, a draft receipt and warnings out. Saves nothing.

        The photo is the whole request body, not a form upload: the form parser
        writes big uploads to a temporary file, and a photo must stay in memory.
        """
        require_viewer(db())
        if scanner is None:
            raise ApiError("Scanning isn't available on this computer.", 503)
        request.max_content_length = MAX_PHOTO_BYTES
        try:
            photo = request.get_data()
        except RequestEntityTooLarge:
            raise ApiError("That photo is too big. The limit is 10 MB.", 413)
        try:
            image = scanners.load_image(photo)
        except scanners.ScanError:
            raise ApiError("That file isn't a photo we can read. Use a JPEG, PNG, WebP or HEIC.",
                           415)
        try:
            reply = scanner.scan(image)
        except Exception as error:   # any backend failure is one message to the user
            print(f"scan failed: {type(error).__name__}", flush=True)  # never the contents
            raise ApiError("The scanner had a problem. Try again, or type it in.", 502)
        try:
            return jsonify(scan.check_reply(reply))
        except scan.Rejected:
            raise ApiError("We couldn't read that receipt. Try a straighter, brighter photo,"
                           " or type it in.", 422)

    # --- settle-ups (W3) -----------------------------------------------------

    @app.get("/api/config")
    def config():
        out = {"demo": demo, "inbox_url": inbox_url}
        if public_demo:
            out["public_demo"] = True   # the frontend shows the demo banner
        if accounts_mode:
            out["accounts"] = True      # X2: sign in with Firebase; no Viewing as
            out.update(web_config or {})   # X2 part 2: firebase, auth_emulator
        return jsonify(out)

    # --- the inbox, through the app (P4) -------------------------------------

    @app.get("/inbox")
    def inbox():
        """The service's own read-only /inbox page, passed through unchanged.

        The service listens on 127.0.0.1 only, so a phone or a container's one
        public port can't reach it. This fetches exactly /inbox (no query, no
        other path, GET only) and returns the service's status, content type
        and bytes. Its meta refresh reloads /inbox, i.e. this route again.
        """
        def unavailable():
            return ("The payment service isn't answering, so the inbox can't be shown."
                    " Start the app again (it starts the service).", 502,
                    {"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"})
        if not service_url:
            return unavailable()
        try:
            with urllib.request.urlopen(service_url.rstrip("/") + "/inbox",
                                        timeout=INBOX_TIMEOUT) as r:
                status, headers, body = r.status, r.headers, r.read()
        except urllib.error.HTTPError as error:   # the service answered, not 200
            status, headers, body = error.code, error.headers, error.read()
        except (urllib.error.URLError, OSError):
            return unavailable()
        return body, status, {"Content-Type": headers.get("Content-Type", "text/html"),
                              "Cache-Control": "no-store"}

    @app.post("/api/groups/<int:group_id>/settle-ups")
    def create_settle_up(group_id):
        """Approve: one settle-up covering the group's open outings.

        Decision 51: the browser makes client_key when the Approve screen opens
        and sends it with every copy of this request. However many copies
        arrive, one settle-up is created and one runner started; repeats get
        the existing settle-up back (200).
        """
        conn = db()
        body = json_body()
        check_keys(body, {"client_key", "outing_ids"}, {"crash_on_step", "outing_revisions"},
                   "settle-up")
        client_key = text(body["client_key"], "client_key")
        outing_ids = body["outing_ids"]
        if not isinstance(outing_ids, list) or not all(is_id(i) for i in outing_ids) \
                or len(set(outing_ids)) != len(outing_ids):
            raise ApiError("outing_ids must be a list of different outing ids")
        # Decision 125: the revision of each outing the Approve screen showed.
        revisions = body.get("outing_revisions")
        if revisions is not None and not (
                isinstance(revisions, dict)
                and sorted(revisions) == sorted(str(i) for i in outing_ids)
                and all(is_id(v) for v in revisions.values())):
            raise ApiError("outing_revisions must give a revision for each of outing_ids")
        crash = body.get("crash_on_step")
        if crash is not None:
            if not demo:
                raise ApiError("crash_on_step needs the app started with --demo")
            if not is_id(crash):
                raise ApiError("crash_on_step must be a positive integer")
        viewer = require_member(conn, group_id)
        client_body = canonical({"group_id": group_id,
                                 **{k: v for k, v in body.items() if k != "client_key"}})

        def repeat(existing):
            if existing["client_body"] != client_body:
                raise ApiError("This client_key was already used for a different settle-up", 422)
            return jsonify(settle_up_view(conn, existing)), 200

        existing = store.settle_up_for_key(conn, client_key)
        if existing:
            return repeat(existing)
        # Decision 80: check the service answers before creating or locking
        # anything, so a down service leaves the group exactly as it was.
        if not settleup.service_is_up(service_url):
            raise ApiError("The payment service isn't running. Start the app again"
                           " (it starts the service), then press Approve again.", 503)
        unfinished = store.unfinished_settle_up(conn, group_id)
        if unfinished:
            refreshed(conn, unfinished)  # it may have finished unrecorded

        with store.transaction(conn):
            # Checked again under the write lock: a copy of this request may
            # have created the settle-up since the check above.
            existing = store.settle_up_for_key(conn, client_key)
            if existing:
                return repeat(existing)
            unfinished = store.unfinished_settle_up(conn, group_id)
            if unfinished:
                raise ApiError(f"A settle-up is already in progress (settle-up "
                               f"{unfinished['id']}). Finish it first.", 409)
            open_ids = store.unsettled_outing_ids(conn, group_id)
            if not open_ids:
                raise ApiError("Nothing to settle: this group has no open outings")
            if sorted(outing_ids) != sorted(open_ids) or (revisions is not None and any(
                    store.outing_row(conn, i)["revision"] != revisions[str(i)]
                    for i in open_ids)):
                raise ApiError("The outings changed since you opened this screen."
                               " Review again.", 409)
            names = {p["id"]: p["name"] for p in store.list_people(conn)}
            receipts, _separately = open_group_receipts(conn, open_ids, names)
            event = {"receipts": receipts}
            # Counting the requests split.py will produce, not computing money.
            payment_count = len(split.split(event))
            if crash is not None and crash > payment_count:
                raise ApiError(f"This settle-up sends {payment_count} payment requests;"
                               f" crash_on_step must be at most {payment_count}")
            settle_up_id = store.insert_settle_up(
                conn, group_id, open_ids, client_key, client_body, canonical(event),
                payment_count, crash)
            store.add_activity(conn, group_id, viewer, "settled_up",
                               settle_up_id=settle_up_id, count=payment_count)
        row = store.get_settle_up(conn, settle_up_id)
        start_runner(row, crash_on_step=crash)  # the crash applies to the first start only
        return jsonify(settle_up_view(conn, row)), 201

    @app.get("/api/settle-ups/<int:settle_up_id>")
    def get_settle_up(settle_up_id):
        conn = db()
        return jsonify(settle_up_view(conn, require_settle_up(conn, settle_up_id)))

    @app.post("/api/settle-ups/<int:settle_up_id>/resume")
    def resume(settle_up_id):
        """Start the runner again on the same run database. It finds the
        interrupted step IN_PROGRESS and retries it with its stored token, so
        the service returns the saved response instead of a second request.
        Never armed with a crash (decision 27 would make it crash again)."""
        conn = db()
        row = require_settle_up(conn, settle_up_id)
        require_member(conn, row["group_id"])
        row, running, _steps = refreshed(conn, row)
        if row["completed_at"]:
            raise ApiError("This settle-up already finished", 409)
        if running:
            raise ApiError("This settle-up is already sending", 409)
        if not settleup.service_is_up(service_url):
            raise ApiError("The payment service isn't running. Start the app again"
                           " (it starts the service), then press Resume.", 503)
        if not start_runner(row):
            raise ApiError("This settle-up is already sending", 409)
        return jsonify(settle_up_view(conn, row)), 202

    def resume_unfinished():
        """P5 (decision 180): at startup, start the runner of every unfinished,
        non-seeded settle-up, through the same start_runner as the Resume
        button. Never armed with a crash. Returns [(settle_up_id, group_id)]."""
        conn = store.connect(db_path)
        started = []
        try:
            ids = [r["id"] for r in conn.execute(
                "SELECT id FROM settle_ups WHERE completed_at IS NULL AND seeded = 0"
                " ORDER BY id")]
            for settle_up_id in ids:
                row, running, _steps = refreshed(conn, store.get_settle_up(conn, settle_up_id))
                if row["completed_at"] or running:
                    continue
                if start_runner(row):
                    started.append((row["id"], row["group_id"]))
        finally:
            conn.close()
        return started

    app.resume_unfinished = resume_unfinished   # main() calls it at startup

    @app.put("/api/settle-ups/<int:settle_up_id>/payments/<int:position>/paid")
    def mark_paid(settle_up_id, position):
        return set_paid(settle_up_id, position, True)

    @app.delete("/api/settle-ups/<int:settle_up_id>/payments/<int:position>/paid")
    def unmark_paid(settle_up_id, position):
        return set_paid(settle_up_id, position, False)

    # --- the built frontend --------------------------------------------------

    @app.get("/")
    @app.get("/<path:path>")
    def frontend(path=""):
        """Serve frontend/dist. Any page path gets index.html, so refreshing
        /outings/3 loads the app and React Router shows the right page."""
        if path == "api" or path.startswith("api/"):
            raise ApiError("Not found", 404)
        if not (dist_dir / "index.html").is_file():
            return ("Frontend not built: run `npm install && npm run build` in frontend/",
                    503, {"Content-Type": "text/plain; charset=utf-8"})
        if path and (dist_dir / path).is_file():
            return send_from_directory(dist_dir, path)
        return send_from_directory(dist_dir, "index.html")

    return app


# --- request checking ----------------------------------------------------------

def json_body():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ApiError("The request body must be a JSON object")
    return body


def canonical(obj):
    """One spelling per JSON value, so key order or spacing can't make an
    honest retry look like a different request."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def check_keys(obj, required, optional, where):
    if not isinstance(obj, dict):
        raise ApiError(f"{where} must be an object")
    missing = sorted(required - set(obj))
    unknown = sorted(set(obj) - required - optional)
    if missing:
        raise ApiError(f"{where}: missing {', '.join(missing)}")
    if unknown:
        raise ApiError(f"{where}: unknown {', '.join(unknown)}")


def text(value, where):
    if not isinstance(value, str) or not value.strip():
        raise ApiError(f"{where} must be a non-empty string")
    return value.strip()


def is_id(value):
    # split.is_cents is "an int that isn't a bool"; True would otherwise act as id 1.
    return split.is_cents(value) and value > 0


def person_ids(conn, ids, where):
    if not isinstance(ids, list) or not all(is_id(i) for i in ids):
        raise ApiError(f"{where} must be a list of person ids")
    if len(set(ids)) != len(ids):
        raise ApiError(f"{where} lists someone twice")
    if accounts_on():
        # X2: only people the caller shares a group with (and the caller);
        # anyone else reads as unknown. Others join through an invite link.
        known = store.visible_person_ids(conn, g.viewer) if g.viewer else set()
    else:
        known = store.existing_person_ids(conn, ids) if ids else set()
    unknown = sorted(set(ids) - known)
    if unknown:
        raise ApiError(f"{where}: no person with id {', '.join(map(str, unknown))}")
    return ids


def require_settle_up(conn, settle_up_id):
    row = store.get_settle_up(conn, settle_up_id)
    if row is None:
        raise ApiError("No such settle-up", 404)
    return row


def require_outing(conn, outing_id):
    """A saved, not deleted outing in the app's shape, or 404."""
    outing = store.load_outing(conn, outing_id)
    if outing is None:
        raise ApiError("No such outing", 404)
    return outing


def outing_content(outing):
    """What an outing says, ids and order of sharers aside: two equal results
    mean an edit would change nothing (decision 124)."""
    keep = ("label", "payer_id", "kind", "printed_total_cents", "total_cents", "tax_cents",
            "tip_cents")
    receipts = []
    for r in outing["receipts"]:
        out = {k: r[k] for k in keep if k in r}
        if r["kind"] == "even":
            out["split_evenly_among"] = sorted(r["split_evenly_among"])
        else:
            out["items"] = [{"name": i["name"], "price_cents": i["price_cents"],
                             "shared_by": sorted(i["shared_by"])} for i in r["items"]]
        receipts.append(out)
    return canonical({"title": outing["title"], "date": outing["date"], "receipts": receipts})


def require_group(conn, group_id):
    group = store.get_group(conn, group_id)
    if group is None:
        raise ApiError("No such group", 404)
    return group


# Decision 104: writes come from a member. The browser sends its "Viewing as"
# person in X-Viewer-Id. This is a membership check, not authentication:
# anyone can pick anyone (real login is X2). Reads stay open (decision 77).
VIEWER_HEADER = "X-Viewer-Id"


def accounts_on():
    """True while serving a request in accounts mode (X2)."""
    return g.get("accounts_mode", False)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def require_viewer(conn):
    """The viewer's person id from the header, or 403. Accounts mode: the
    signed-in caller's person; X-Viewer-Id is ignored."""
    if accounts_on():
        if g.viewer is None:
            raise ApiError("Finish signing up first.", 403)
        return g.viewer
    raw = request.headers.get(VIEWER_HEADER, "")
    if not (raw.isascii() and raw.isdigit() and raw[0] != "0") \
            or not store.existing_person_ids(conn, [int(raw)]):
        raise ApiError("Pick who you are (Viewing as) first.", 403)
    return int(raw)


def require_member(conn, group_id):
    """404 for a missing group, 403 unless the viewer is one of its members.
    Every route that changes a group calls this (S4's edit and delete must too)."""
    require_group(conn, group_id)
    viewer = require_viewer(conn)
    if viewer not in {m["id"] for m in store.group_members(conn, group_id)}:
        if accounts_on():   # authenticate() already said 404; never reveal the group
            raise ApiError("No such group", 404)
        raise ApiError("You're not in this group. Switch Viewing as to a member to make changes.",
                       403)
    return viewer


def checked_outing(conn, group_id, body):
    """Check an outing body and return (outing, names).

    The app checks the shape and that everyone is in the group; split.validate
    checks the amounts and the math (positive totals, no negative person
    subtotal after discounts, at most 10 people).
    """
    require_group(conn, group_id)
    members = {m["id"]: m["name"] for m in store.group_members(conn, group_id)}

    def member(pid, where):
        if not is_id(pid) or pid not in members:
            raise ApiError(f"{where}: {pid!r} is not a member of this group")
        return pid

    def members_list(ids, where):
        if not isinstance(ids, list):
            raise ApiError(f"{where} must be a list of person ids")
        return [member(pid, where) for pid in ids]

    check_keys(body, OUTING_KEYS, OUTING_OPTIONAL, "outing")
    date = body.get("date")
    if date is not None:
        date = text(date, "date")
        try:
            Date.fromisoformat(date)
        except ValueError:
            raise ApiError("date must look like 2026-11-20")
    outing = {"title": text(body["title"], "title"), "date": date, "receipts": []}
    receipts = body["receipts"]
    if not isinstance(receipts, list) or not receipts:
        raise ApiError("An outing needs at least one receipt")

    for n, raw in enumerate(receipts, start=1):
        where = f"receipt {n}"
        kind = raw.get("kind") if isinstance(raw, dict) else None
        if kind not in ("itemized", "even"):
            raise ApiError(f'{where}: kind must be "itemized" or "even"')
        check_keys(raw, ITEMIZED_KEYS if kind == "itemized" else EVEN_KEYS,
                   RECEIPT_OPTIONAL, where)
        printed = printed_total(raw, where)
        receipt = {"label": text(raw["label"], f"{where} label"),
                   "payer_id": member(raw["payer_id"], f"{where} payer"),
                   "kind": kind, "printed_total_cents": printed}
        if kind == "even":
            receipt["total_cents"] = raw["total_cents"]
            receipt["split_evenly_among"] = members_list(
                raw["split_evenly_among"], f"{where} split_evenly_among")
        else:
            receipt["tax_cents"] = raw["tax_cents"]
            receipt["tip_cents"] = raw["tip_cents"]
            if not isinstance(raw["items"], list):
                raise ApiError(f"{where}: items must be a list")
            receipt["items"] = []
            for i, item in enumerate(raw["items"], start=1):
                check_keys(item, ITEM_KEYS, set(), f"{where} item {i}")
                receipt["items"].append({
                    "name": item["name"], "price_cents": item["price_cents"],
                    "shared_by": members_list(item["shared_by"], f"{where} item {i} shared_by"),
                })
        outing["receipts"].append(receipt)

    try:
        split.validate(store.outing_event(outing, members, draft_receipt_ids(outing)))
    except split.InvalidEvent as error:
        raise ApiError(str(error))
    return outing, members


def printed_total(raw, where):
    printed = raw.get("printed_total_cents")
    if printed is not None and not (split.is_cents(printed) and printed > 0):
        raise ApiError(f"{where}: printed_total_cents must be a positive integer or null")
    return printed


def checked_amounts(body):
    """Check a receipt's amounts only (no payer, no sharers) and return it in
    split.py's format plus the printed total.

    split.validate needs a payer and sharers, so one placeholder person stands
    in for all of them. It only lets the engine check the amounts; with one
    person, no share is computed from it.
    """
    kind = body.get("kind")
    if kind not in ("itemized", "even"):
        raise ApiError('kind must be "itemized" or "even"')
    check_keys(body, TOTAL_ITEMIZED_KEYS if kind == "itemized" else TOTAL_EVEN_KEYS,
               RECEIPT_OPTIONAL, "receipt")
    printed = printed_total(body, "receipt")
    who = ["?"]
    receipt = {"id": "R", "payer": who[0]}
    if kind == "even":
        receipt.update(total_cents=body["total_cents"], split_evenly_among=who)
    else:
        if not isinstance(body["items"], list):
            raise ApiError("receipt: items must be a list")
        items = []
        for i, item in enumerate(body["items"], start=1):
            check_keys(item, TOTAL_ITEM_KEYS, set(), f"receipt item {i}")
            items.append({**item, "shared_by": who})
        receipt.update(items=items, tax_cents=body["tax_cents"], tip_cents=body["tip_cents"])
    try:
        split.validate({"receipts": [receipt]})
    except split.InvalidEvent as error:
        raise ApiError(str(error).replace("receipt 'R'", "receipt"))
    return receipt, printed


def draft_receipt_ids(outing):
    """Event receipt ids for an outing that isn't saved yet."""
    return [f"#{n} {r['label']}" for n, r in enumerate(outing["receipts"], start=1)]


# --- views ---------------------------------------------------------------------

def group_detail(conn, group_id):
    group = require_group(conn, group_id)
    outings = []
    for outing_id in store.group_outing_ids(conn, group_id):
        view = saved_outing_view(conn, outing_id)
        outings.append({**{key: view[key] for key in ("id", "title", "date", "total_cents")},
                        "status": view["status"]})
    return {**group, "members": store.group_members(conn, group_id), "outings": outings}


def group_balances(conn, group_id):
    """Running balances across a group's unsettled outings (decisions 49, 50).

    All unsettled outings become one split.py event, the same event a W3
    settle-up hands the runner, so the preview is exactly what would be sent.
    Rounding therefore happens once across the group: a group share can be 1
    cent off the sum of the outings' own shares (decision 16).
    """
    group = require_group(conn, group_id)
    members = store.group_members(conn, group_id)
    names = {p["id"]: p["name"] for p in store.list_people(conn)}
    ids = {name: pid for pid, name in names.items()}
    outing_ids = store.unsettled_outing_ids(conn, group_id)
    receipts, separately = open_group_receipts(conn, outing_ids, names)

    shares, balances, payments, paid = {}, {}, [], {}
    if receipts:  # split.py needs at least one receipt
        event = {"receipts": receipts}
        shares = split.compute_shares(event)
        balances = split.balances(event, shares)
        payments = split.settle(balances)
        for r in receipts:
            paid[r["payer"]] = paid.get(r["payer"], 0) + split.receipt_total(r)

    # Every member is listed; someone in no unsettled outing is all zeros.
    # Anyone in an outing is always a member (outings only accept members).
    people = sorted({m["name"] for m in members} | set(shares))
    return {
        "group": group,
        "unsettled_outing_count": len(outing_ids),
        "people": [{"id": ids[name], "name": name, "share_cents": shares.get(name, 0),
                    "paid_cents": paid.get(name, 0), "balance_cents": balances.get(name, 0)}
                   for name in people],
        "payments": [{"payer": {"id": ids[payer], "name": payer},
                      "payee": {"id": ids[payee], "name": payee}, "amount_cents": amount}
                     for payer, payee, amount in payments],
        "payments_if_settled_separately_count": separately,
        # Decision 125: Approve sends these back, so an outing edited after the
        # preview was shown is noticed. Read with the preview, from the same outings.
        "open_outing_revisions": {str(i): store.outing_row(conn, i)["revision"]
                                  for i in outing_ids},
    }


def open_group_receipts(conn, outing_ids, names):
    """One combined list of split.py receipts for these outings (decision 50),
    plus how many payments settling each outing alone would take.

    Both the hub's balances and a settle-up's event come from here, so the
    preview is exactly what Approve sends.
    """
    events = [saved_outing_event(conn, outing_id, names) for outing_id in outing_ids]
    receipts = [r for event in events for r in event["receipts"]]
    # Counting payments, not money math: how many requests settling each
    # outing on its own would take, to compare with the netted list.
    separately, _netted = split.netting_counts(events)
    return receipts, separately


def saved_outing_event(conn, outing_id, names):
    """A saved outing as a split.py event, with receipt ids "o<outing>/r<receipt>"
    so several outings combine into one event without id collisions."""
    outing = store.load_outing(conn, outing_id)
    receipt_ids = [f"o{outing_id}/r{r['id']}" for r in outing["receipts"]]
    return store.outing_event(outing, names, receipt_ids)


def group_history(conn, group_id):
    """insights.compute's input: every outing in the group as a split.py event
    (open, settling and settled alike) and every settle-up's outings."""
    require_group(conn, group_id)
    names = {p["id"]: p["name"] for p in store.list_people(conn)}
    outings = []
    for outing_id in store.group_outing_ids(conn, group_id):
        outing = store.load_outing(conn, outing_id)
        outings.append({"id": outing_id, "title": outing["title"], "date": outing["date"],
                        "event": saved_outing_event(conn, outing_id, names)})
    settle_ups = [{"id": row["id"], "created_at": row["created_at"], "seeded": bool(row["seeded"]),
                   "outing_ids": store.settle_up_outing_ids(conn, row["id"])}
                  for row in reversed(store.group_settle_ups(conn, group_id))]
    return {"members": [m["name"] for m in store.group_members(conn, group_id)],
            "outings": outings, "settle_ups": settle_ups}


def seed_demo_history(db_path, path=DEMO_HISTORY):
    """--demo: add the Roommates sample history (X1) unless the group exists.

    Everything comes from the fixture, so the seed and the tests can't drift.
    Its settle-ups are inserted directly as completed and seeded: runner.py and
    the payment service never see them, so service.log and the inbox show only
    what happens live. Returns True if it seeded anything.
    """
    history = json.loads(Path(path).read_text())
    conn = store.connect(db_path)
    try:
        with store.transaction(conn):
            if conn.execute("SELECT 1 FROM groups WHERE name = ?",
                            (history["group"],)).fetchone():
                return False
            for name in history["members"]:
                if store.person_id(conn, name) is None:
                    conn.execute("INSERT INTO people (name) VALUES (?)", (name,))
            ids = {name: store.person_id(conn, name) for name in history["members"]}
            group_id = store.insert_group(conn, history["group"], list(ids.values()))
            outing_ids = []
            # S-D (decision 137): sample feed entries, sorted by time at the end
            # so the feed reads in date order. An outing is "added" by the payer
            # of its first receipt; a seeded settle-up has no actor.
            entries = []
            for outing in history["outings"]:
                shaped = {"title": outing["title"], "date": outing["date"],
                          "receipts": [sample_receipt(r, ids) for r in outing["receipts"]]}
                created_at = f"{outing['date']}T20:00:00+00:00"
                outing_ids.append(store.insert_outing(
                    conn, group_id, shaped, None, None, created_at=created_at))
                entries.append((created_at, ids[outing["receipts"][0]["payer"]], "outing_added",
                                {"outing_id": outing_ids[-1], "title": outing["title"]}))
            names = {pid: name for name, pid in ids.items()}
            for number, s in enumerate(history["settle_ups"], start=1):
                chosen = [outing_ids[i] for i in s["outings"]]
                receipts, _separately = open_group_receipts(conn, chosen, names)
                event = {"receipts": receipts}
                settle_up_id = store.insert_settle_up(
                    conn, group_id, chosen, f"seed:{history['group']}:{number}", "{}",
                    canonical(event),
                    len(split.split(event)), None, created_at=s["created_at"], seeded=True)
                conn.execute("UPDATE settle_ups SET completed_at = ? WHERE id = ?",
                             (s["completed_at"], settle_up_id))
                entries.append((s["created_at"], None, "settled_up",
                                {"settle_up_id": settle_up_id,
                                 "count": store.get_settle_up(conn, settle_up_id)["payment_count"]}))
            for created_at, actor, kind, facts in sorted(entries, key=lambda e: e[0]):
                store.add_activity(conn, group_id, actor, kind, seeded=True,
                                   created_at=created_at, **facts)
        return True
    finally:
        conn.close()


def settle_up_state(row, running):
    """completed, sending, or interrupted (not finished and no runner running)."""
    if row["completed_at"]:
        return "completed"
    return "sending" if running else "interrupted"


def build_settle_up_view(conn, row, running, steps, demo, inbox_url, run_db):
    """What the status page shows (decision 54). Each payment's status comes
    from the runner's own database:
      PENDING -> pending; IN_PROGRESS -> sending while the runner runs,
      unconfirmed once it has stopped (window B or C: the request may or may
      not have arrived; Resume settles it with the same token);
      COMPLETED -> delivered, with the service's request_id.
    Before the runner has written its steps, the list is split.py's output for
    the stored event, all pending.
    """
    ids = {p["name"]: p["id"] for p in store.list_people(conn)}
    state = settle_up_state(row, running)

    def person(name):
        return {"id": ids.get(name), "name": name}

    payments = []
    if row["seeded"]:
        # X1: --demo sample history. Never sent: no runner, no service, no inbox.
        planned = split.split(json.loads(row["event_json"]))
        payments = [{"position": n, "payer": person(payer), "payee": person(payee),
                     "amount_cents": amount, "status": "sample", "request_id": None}
                    for n, (payer, payee, amount) in enumerate(planned, start=1)]
    elif steps:
        for s in steps:
            status = {"PENDING": "pending", "COMPLETED": "delivered"}.get(
                s["status"], "sending" if running else "unconfirmed")
            request_id = None
            if s["status"] == "COMPLETED":
                request_id = json.loads(s["response_body"])["request_id"]
            payments.append({"position": s["position"], "payer": person(s["payer"]),
                             "payee": person(s["payee"]), "amount_cents": s["amount_cents"],
                             "status": status, "request_id": request_id})
    else:
        planned = split.split(json.loads(row["event_json"]))
        payments = [{"position": n, "payer": person(payer), "payee": person(payee),
                     "amount_cents": amount, "status": "pending", "request_id": None}
                    for n, (payer, payee, amount) in enumerate(planned, start=1)]

    # S-A: who marked each delivered payment paid, and when.
    marks = store.payment_marks(conn, row["id"])
    names = {pid: name for name, pid in ids.items()}
    for p in payments:
        mark = marks.get(p["position"])
        p["paid"] = mark and {"by": {"id": mark["by"], "name": names.get(mark["by"])},
                              "at": mark["at"]}

    message = None
    if state == "interrupted":
        message = settleup.exit_message(row["last_exit_code"])
    outings = []
    for outing_id in store.settle_up_outing_ids(conn, row["id"]):
        outing = store.load_outing(conn, outing_id)
        outings.append({"id": outing_id, "title": outing["title"], "date": outing["date"]})
    view = {
        "id": row["id"],
        "group": store.get_group(conn, row["group_id"]),
        "created_at": row["created_at"],
        "completed_at": row["completed_at"],
        "state": state,
        "message": message,
        "can_resume": state == "interrupted",
        "payment_count": row["payment_count"],
        "payments": payments,
        "paid_count": len(marks),
        "outings": outings,
        "seeded": bool(row["seeded"]),
        "inbox_url": None if row["seeded"] else inbox_url,
    }
    if demo:
        view["crash_on_step"] = row["crash_on_step"]
        view["log"] = settleup.tail(run_db.with_suffix(".log"))
    return view


def saved_outing_view(conn, outing_id):
    outing = store.load_outing(conn, outing_id)
    if outing is None:
        raise ApiError("No such outing", 404)
    group = store.get_group(conn, outing["group_id"])
    # Look names up among all people, so a saved outing always renders.
    names = {p["id"]: p["name"] for p in store.list_people(conn)}
    receipt_ids = [f"o{outing_id}/r{r['id']}" for r in outing["receipts"]]
    view = outing_view(outing, names, receipt_ids)
    # Decision 81: open (in no settle-up), settling (approved, not finished
    # sending; locked) or settled.
    settle_up = store.settle_up_of_outing(conn, outing_id)
    status = "open" if settle_up is None else (
        "settled" if settle_up["completed_at"] else "settling")
    return {"id": outing_id, "group": group, "created_at": outing["created_at"],
            "status": status,
            "settle_up": settle_up and {
                "id": settle_up["id"], "completed_at": settle_up["completed_at"],
                # Decision 88: who was sent a request in that settle-up. It nets
                # every outing in it, so this outing's balance isn't what was asked.
                "requested_person_ids": requested_ids(settle_up, names),
                **paid_people(conn, settle_up, names)},
            **view}


def requested_ids(settle_up, names):
    """The people asked to pay in a settle-up: the payers of split.py's payments
    for its stored event, the same list the runner sends (decision 11)."""
    ids = {name: pid for pid, name in names.items()}
    payers = {payer for payer, _, _ in split.split(json.loads(settle_up["event_json"]))}
    return sorted(ids[name] for name in payers)


def paid_people(conn, settle_up, names):
    """Decision 112: the payers whose every request in this settle-up is marked
    paid, and whether all of them are. Step positions follow split.py's payment
    order (the runner stores them in that order), so position n is payment n.
    A seeded sample was never sent, so nothing in it counts as paid."""
    marks = store.payment_marks(conn, settle_up["id"])
    payments = split.split(json.loads(settle_up["event_json"]))
    unpaid = {payer for n, (payer, _, _) in enumerate(payments, start=1) if n not in marks}
    ids = {name: pid for pid, name in names.items()}
    paid = {payer for payer, _, _ in payments} - unpaid
    return {"paid_person_ids": sorted(ids[name] for name in paid),
            "all_paid": bool(payments) and not unpaid and not settle_up["seeded"]
                        and settle_up["completed_at"] is not None}


def outing_view(outing, names, receipt_ids):
    """What the review screen and outing detail show. All money from split.py.

    Payments are only what this outing would need on its own: a settle-up nets
    every unsettled outing in the group together (decisions 49, 65).
    """
    event = store.outing_event(outing, names, receipt_ids)
    shares = split.compute_shares(event)
    balances = split.balances(event, shares)
    ids = {name: pid for pid, name in names.items()}

    def person(pid):
        return {"id": pid, "name": names[pid]}

    receipts, paid, had = [], {}, {name: [] for name in shares}
    for receipt, entry in zip(outing["receipts"], event["receipts"]):
        computed = split.receipt_total(entry)
        printed = receipt["printed_total_cents"]
        out = {"label": receipt["label"], "payer": person(receipt["payer_id"]),
               "kind": receipt["kind"]}
        if receipt["kind"] == "even":
            out["total_cents"] = receipt["total_cents"]
            out["split_evenly_among"] = [person(p) for p in receipt["split_evenly_among"]]
            for name in entry["split_evenly_among"]:
                had[name].append({"receipt": receipt["label"], "name": receipt["label"],
                                  "price_cents": receipt["total_cents"],
                                  "split_ways": len(entry["split_evenly_among"])})
        else:
            out["items"] = [{"name": item["name"], "price_cents": item["price_cents"],
                             "shared_by": [person(p) for p in item["shared_by"]]}
                            for item in receipt["items"]]
            out["tax_cents"] = receipt["tax_cents"]
            out["tip_cents"] = receipt["tip_cents"]
            for item in entry["items"]:
                for name in item["shared_by"]:
                    had[name].append({"receipt": receipt["label"], "name": item["name"],
                                      "price_cents": item["price_cents"],
                                      "split_ways": len(item["shared_by"])})
        out["printed_total_cents"] = printed
        out["computed_total_cents"] = computed
        out["matches_printed"] = None if printed is None else printed == computed
        receipts.append(out)
        paid[entry["payer"]] = paid.get(entry["payer"], 0) + computed

    return {
        "title": outing["title"],
        "date": outing["date"],
        "receipts": receipts,
        "total_cents": sum(r["computed_total_cents"] for r in receipts),
        "people": [
            {"id": ids[name], "name": name, "share_cents": shares[name],
             "paid_cents": paid.get(name, 0), "balance_cents": balances[name],
             "items": had[name]}
            for name in sorted(shares)
        ],
        "payments_if_settled_alone": [
            {"payer": person(ids[payer]), "payee": person(ids[payee]), "amount_cents": amount}
            for payer, payee, amount in split.settle(balances)
        ],
    }


# --- samples -------------------------------------------------------------------

def event_people(event):
    people = set()
    for r in event["receipts"]:
        people.add(r["payer"])
        if "items" in r:
            for item in r["items"]:
                people.update(item["shared_by"])
        else:
            people.update(r["split_evenly_among"])
    return people


def sample_receipt(r, ids):
    """A fixture receipt in the API's shape. Fixtures carry no printed total."""
    out = {"label": r["id"], "payer_id": ids[r["payer"]]}
    if "items" in r:
        out["kind"] = "itemized"
        out["items"] = [{"name": i["name"], "price_cents": i["price_cents"],
                         "shared_by": [ids[n] for n in i["shared_by"]]} for i in r["items"]]
        out["tax_cents"] = r["tax_cents"]
        out["tip_cents"] = r["tip_cents"]
    else:
        out["kind"] = "even"
        out["total_cents"] = r["total_cents"]
        out["split_evenly_among"] = [ids[n] for n in r["split_evenly_among"]]
    out["printed_total_cents"] = None
    return out


def main():
    parser = argparse.ArgumentParser(description="Tabby, the bill splitter app")
    parser.add_argument("--db", default=str(ROOT / "data" / "app.db"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--service-port", type=int, default=8001,
                        help="port for the mock payment service (a free one if taken)")
    parser.add_argument("--reset", action="store_true",
                        help="delete the app database, the service database and all runs first")
    parser.add_argument("--demo", action="store_true",
                        help='show the "crash on payment K" control (decision 55)')
    parser.add_argument("--demo-slow", action="store_true",
                        help="--demo, plus the payment service waits 2 s after recording each"
                             " request, so killing the runner by hand lands in window C (decision 92)")
    parser.add_argument("--public-demo", action="store_true",
                        help="--demo for strangers (P4): a demo banner, no receipt scanning, a"
                             " small request size limit, served by waitress")
    parser.add_argument("--product", action="store_true",
                        help="the product server (P5): accounts mode is required, no demo"
                             " features, no receipt scanning, a small request size limit,"
                             " waitress, and unfinished settle-ups resume at start")
    parser.add_argument("--resume-on-start", action="store_true",
                        help="at start, resume every unfinished settle-up (--product implies it)")
    args = parser.parse_args()
    if args.product:
        for flag in ("demo", "demo_slow", "public_demo", "reset"):
            if getattr(args, flag):
                parser.error(f"--product can't be combined with --{flag.replace('_', '-')}:"
                             " product data is never reset and has no demo features")
        if not (os.environ.get(accounts.PROJECT_VAR) or "").strip():
            parser.error(f"--product needs accounts mode: set {accounts.PROJECT_VAR},"
                         " FIREBASE_API_KEY and FIREBASE_AUTH_DOMAIN")
    args.demo = args.demo or args.demo_slow or args.public_demo
    try:
        scanner = None if (args.public_demo or args.product) else scanners.choose_scanner(os.environ)
    except ValueError as error:
        parser.error(str(error))
    # X2: accounts mode is on only with FIREBASE_PROJECT_ID and no demo mode.
    project = accounts.project_from_env(os.environ, args.demo)
    web_config = None
    if project:
        refusal = accounts.emulator_refusal(os.environ, args.host)
        if refusal:
            parser.error(refusal)
        try:
            web_config = accounts.web_config(os.environ, project)
        except ValueError as error:
            parser.error(str(error))
    verifier = accounts.firebase_verifier(project) if project else None
    data_dir = Path(args.db).resolve().parent
    if args.reset:
        reset_data(data_dir)
    store.init_db(args.db, reset=args.reset, seed_people=verifier is None)
    if args.demo and seed_demo_history(args.db):
        print("DEMO: added the Roommates sample history (seeded, never sent)")
    service_url = start_service(data_dir, args.service_port,
                                delay_ms=DEMO_SLOW_DELAY_MS if args.demo_slow else 0)
    app = create_app(args.db, service_url=service_url, demo=args.demo, data_dir=data_dir,
                     scanner=scanner, inbox_through_app=True, public_demo=args.public_demo,
                     verifier=verifier, web_config=web_config, product=args.product)
    print(f"app:   http://{args.host}:{args.port}")
    if verifier:
        print(f"ACCOUNTS MODE: Firebase project {project}; every /api request needs a Firebase"
              " ID token. Viewing as and the /inbox page are off"
              f" (service at {service_url}, log: {data_dir / 'service.log'})")
        if os.environ.get(accounts.EMULATOR_VAR):
            print(f"ACCOUNTS: using the Auth emulator at {os.environ[accounts.EMULATOR_VAR]}:"
                  " unsigned emulator tokens are accepted. Never set"
                  f" {accounts.EMULATOR_VAR} on a real server.")
    else:
        if os.environ.get(accounts.PROJECT_VAR):
            print(f"{accounts.PROJECT_VAR} is ignored in demo modes")
        print("VIEWING-AS MODE: no sign-in; the browser picks who you are (not authentication)")
        print(f"inbox: http://{args.host}:{args.port}/inbox  (the service's own page, through the"
              f" app; service at {service_url}, log: {data_dir / 'service.log'})")
    if args.public_demo:
        print("PUBLIC DEMO: demo banner on, receipt scanning off, served by waitress")
    if args.product:
        print("PRODUCT MODE: real accounts, no demo features, receipt scanning off,"
              " served by waitress, unfinished settle-ups resume at start")
    if args.product or args.resume_on_start:
        for settle_up_id, group_id in app.resume_unfinished():
            print(f"AUTO-RESUME: settle-up {settle_up_id} (group {group_id})", flush=True)
    if args.demo:
        print("DEMO MODE: the settle-up screen offers a crash on payment K")
    if args.demo_slow:
        print(f"DEMO SLOW: the service answers {DEMO_SLOW_DELAY_MS} ms after recording each request."
              " While a settle-up sends, stop the runner from another terminal with:"
              "  pkill -9 -f runner.py")
    if args.public_demo or args.product:
        # A production server (P4): one process with threads, serving this same
        # app object, so there is still exactly one service (decision 80).
        # SIGTERM's sys.exit stops it cleanly and atexit stops the service.
        import waitress
        waitress.serve(app, host=args.host, port=args.port, threads=8)
        return
    # Never the reloader: it runs main() in a second process, which would start
    # a second service. The service starts here, in the serving process only.
    app.run(host=args.host, port=args.port, debug=False, use_reloader=False, threaded=True)


def reset_data(data_dir):
    """--reset: everything a settle-up leaves behind, so a fresh demo starts
    with an empty inbox. Only these known names are removed."""
    for name in ("service.db", "service.db-journal", "service.log"):
        (data_dir / name).unlink(missing_ok=True)
    runs = data_dir / "runs"
    if runs.is_dir():
        for path in runs.iterdir():
            path.unlink()
        runs.rmdir()


DEMO_SLOW_DELAY_MS = 2000   # well under the runner's 5 s timeout


def start_service(data_dir, port, delay_ms=0):
    """Start service.py as a subprocess (decision 80) and stop it when the app
    exits. Returns its URL. delay_ms: --demo-slow's response delay (decision 92)."""
    if not port_is_free(port):
        old = port
        port = free_port()
        print(f"port {old} is taken; the payment service uses {port} instead")
    data_dir.mkdir(parents=True, exist_ok=True)
    with open(data_dir / "service.log", "a") as log:
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "service.py"), "--db", str(data_dir / "service.db"),
             "--port", str(port)] + (["--delay-ms", str(delay_ms)] if delay_ms else []),
            stdout=log, stderr=subprocess.STDOUT)

    def stop():
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)

    atexit.register(stop)
    # atexit runs on Ctrl-C and normal exit; make a plain `kill` exit normally too.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    deadline = time.monotonic() + 5
    while True:
        if proc.poll() is not None:
            sys.exit(f"the payment service failed to start; see {data_dir / 'service.log'}")
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            if time.monotonic() > deadline:
                sys.exit("the payment service did not start listening in time")
            time.sleep(0.05)
    return f"http://127.0.0.1:{port}"


def port_is_free(port):
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


if __name__ == "__main__":
    main()
