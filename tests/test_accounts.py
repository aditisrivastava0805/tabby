"""Accounts mode (X2 part 1): Firebase ID tokens, membership on every route,
filtered lists, invite links, and the exactly-once guarantee for a signed-in
member.

Most tests use a fake verifier: a token "uid:<uid>" is valid, anything else
is refused. One test runs firebase-admin itself on emulator-style tokens,
which it verifies offline when FIREBASE_AUTH_EMULATOR_HOST is set.
"""

import base64
import json
import sqlite3
import threading
import time
from collections import Counter

import pytest

import accounts
import app as app_module
import settleup
import store
from test_app import FIXTURES, api_receipt

PROJECT = "demo-tabby"   # a fake project id; no real one is in the repo
GROUP_FIXTURE = json.loads((FIXTURES / "groups" / "group_two_outings.json").read_text())
EXPECTED_ROWS = [(p["payer"], p["payee"], p["amount_cents"])
                 for p in GROUP_FIXTURE["expected"]["payments"]]
UNKNOWN = 999999


def fake_verifier(token):
    if not token.startswith("uid:") or len(token) == 4:
        raise accounts.InvalidToken("fake")
    uid = token[4:]
    return {"uid": uid, "email": f"{uid}@example.com", "name": uid.title()}


def make_app(tmp_path, service=None):
    return app_module.create_app(tmp_path / "data" / "app.db",
                                 service_url=service.url if service else None,
                                 verifier=fake_verifier)


def signed_in(flask_app, uid):
    client = flask_app.test_client()
    client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer uid:{uid}"
    return client


def sign_up(flask_app, uid, name):
    client = signed_in(flask_app, uid)
    response = client.post("/api/me", json={"name": name})
    assert response.status_code == 201, response.get_json()
    return client, response.get_json()["id"]


def join(owner, gid, client):
    token = owner.post(f"/api/groups/{gid}/invites").get_json()["token"]
    response = client.post(f"/api/invites/{token}/accept")
    assert response.status_code == 200, response.get_json()
    return response


def count(flask_app_db, sql):
    conn = sqlite3.connect(flask_app_db)
    try:
        return conn.execute(sql).fetchone()[0]
    finally:
        conn.close()


@pytest.fixture
def world(tmp_path):
    """Alex's group "Tacos" (Alex and Blair) with an outing, a seeded settle-up
    over a second outing, a saved split and an invite; Sam, a stranger in a
    group of his own; Olive, signed up, for the routes any caller may use; and
    Nova, signed in but not signed up."""
    flask_app = make_app(tmp_path)
    alex, alex_id = sign_up(flask_app, "alex-uid", "Alex")
    blair, blair_id = sign_up(flask_app, "blair-uid", "Blair")
    sam, sam_id = sign_up(flask_app, "sam-uid", "Sam")
    gid = alex.post("/api/groups", json={"name": "Tacos", "member_ids": [alex_id]}).get_json()["id"]
    join(alex, gid, blair)
    sam_gid = sam.post("/api/groups", json={"name": "Sam's", "member_ids": [sam_id]}) \
        .get_json()["id"]
    receipt = {"label": "Bill", "payer_id": alex_id, "kind": "even", "total_cents": 2000,
               "split_evenly_among": [alex_id, blair_id]}
    outing = alex.post(f"/api/groups/{gid}/outings",
                       json={"title": "Tacos", "receipts": [receipt]}).get_json()["id"]
    settled = alex.post(f"/api/groups/{gid}/outings",
                        json={"title": "Coffee", "receipts": [receipt]}).get_json()["id"]
    split_id = alex.post(f"/api/groups/{gid}/saved-splits",
                         json={"name": "Us", "person_ids": [alex_id, blair_id]}).get_json()["id"]
    invite = alex.post(f"/api/groups/{gid}/invites").get_json()["token"]
    conn = store.connect(tmp_path / "data" / "app.db")
    with store.transaction(conn):
        settle_up_id = store.insert_settle_up(conn, gid, [settled], "seed-key", "{}",
                                              '{"receipts": []}', 0, None, seeded=True)
    conn.close()
    return {"app": flask_app, "alex": alex, "blair": blair, "sam": sam,
            "nova": signed_in(flask_app, "nova-uid"),
            "olive": sign_up(flask_app, "olive-uid", "Olive")[0], "anon": flask_app.test_client(),
            "ids": {"alex": alex_id, "blair": blair_id, "sam": sam_id},
            "gid": gid, "sam_gid": sam_gid, "outing": outing, "settle_up": settle_up_id,
            "saved_split": split_id, "invite": invite, "db": tmp_path / "data" / "app.db"}


# --- the route walker ---------------------------------------------------------------

GROUP_SCOPED = {"group", "outing", "settle_up", "saved_split", "sample"}
REAL_ARG = {"group_id": "gid", "outing_id": "outing", "settle_up_id": "settle_up",
            "saved_split_id": "saved_split"}


def url_for_rule(rule, w, real):
    """The rule's URL with ids from Alex's group (real) or ids nobody has."""
    url = rule.rule
    for arg in rule.arguments:
        if arg in REAL_ARG:
            value = w[REAL_ARG[arg]] if real else UNKNOWN
        elif arg == "person_id":
            value = w["ids"]["alex"] if real else UNKNOWN
        elif arg == "position":
            value = 1
        elif arg == "token":
            value = w["invite"] if real else "no-such-invite"
        elif arg == "key":
            value = "sushi_dinner"
        elif arg == "path":
            value = "outings/3"   # a page; /api paths are checked below
        else:
            raise AssertionError(f"the walker doesn't know URL argument <{arg}> in {rule.rule}")
        url = url.replace(f"<{arg}>", str(value)).replace(f"<int:{arg}>", str(value)) \
            .replace(f"<path:{arg}>", str(value))
    if rule.endpoint == "sample":
        url += f"?group_id={w['gid'] if real else UNKNOWN}"
    return url


def call(client, method, url):
    body = {} if method in ("POST", "PUT") else None
    return client.open(url, method=method, json=body)


def test_route_walker(world, capsys):
    """Every route the app has, as nobody and as a stranger. A new route that
    isn't in app.ROUTE_ACCESS fails here, so it can't ship unchecked."""
    w = world
    table = []
    rules = [r for r in w["app"].url_map.iter_rules()]
    assert {r.endpoint for r in rules} <= set(app_module.ROUTE_ACCESS), \
        f"classify these in app.ROUTE_ACCESS: " \
        f"{sorted({r.endpoint for r in rules} - set(app_module.ROUTE_ACCESS))}"
    for rule in sorted(rules, key=lambda r: r.rule):
        access = app_module.ROUTE_ACCESS[rule.endpoint]
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            real = url_for_rule(rule, w, real=True)
            unknown = url_for_rule(rule, w, real=False)
            is_api = real.startswith("/api") or rule.endpoint == "inbox"
            checked = []

            # (a) no token
            anon = call(w["anon"], method, real)
            if access == "public":
                assert anon.status_code != 401, (method, real)
                checked.append(f"no token {anon.status_code}")
            elif access == "off":
                assert anon.status_code == 404
                checked.append("no token 404 (off)")
            else:
                assert is_api, rule.rule
                assert anon.status_code == 401, (method, real, anon.status_code)
                assert anon.headers["WWW-Authenticate"] == "Bearer"
                checked.append("no token 401")
                bad = w["anon"].open(real, method=method, json={} if method != "GET" else None,
                                     headers={"Authorization": "Bearer forged"})
                assert bad.status_code == 401
                checked.append("bad token 401")

            # (b) a signed-in stranger (Sam), and someone not signed up (Nova)
            if access in GROUP_SCOPED or access == "self":
                for who in ("sam", "nova"):
                    a = call(w[who], method, real)
                    b = call(w[who], method, unknown)
                    assert a.status_code == b.status_code == 404, (who, method, real,
                                                                   a.get_json(), b.get_json())
                    assert a.get_json() == b.get_json(), (method, real)
                checked.append(f"stranger: real id == unknown id, 404 {a.get_json()['error']!r}")
                # X-Viewer-Id is ignored: naming Alex changes nothing for Sam.
                spoof = w["sam"].open(real, method=method,
                                      json={} if method in ("POST", "PUT") else None,
                                      headers={"X-Viewer-Id": str(w["ids"]["alex"])})
                assert spoof.status_code == 404
                checked.append("X-Viewer-Id ignored")
            elif access in ("token", "person"):
                # Olive, not Sam: accepting the invite here would make Sam a member.
                r = call(w["olive"], method, real)
                assert r.status_code not in (401, 403), (method, real, r.get_json())
                checked.append(f"signed in {r.status_code}")
                if access == "person":
                    n = call(w["nova"], method, real)
                    assert n.status_code == 403
                    assert n.get_json() == {"error": "Finish signing up first."}
                    checked.append("not signed up 403")
            table.append((method, rule.rule, access, "; ".join(checked)))
    # The frontend's catch-all also matches unknown /api paths: sign in first.
    assert w["anon"].get("/api/no-such-route").status_code == 401
    assert w["sam"].get("/api/no-such-route").status_code == 404
    table.append(("GET", "/api/<unknown>", "token", "no token 401; signed in 404"))
    with capsys.disabled():
        print("\nroute walker (accounts mode):")
        for row in table:
            print("  %-6s %-58s %-11s %s" % row)
    assert len(table) >= 40


def test_unclassified_route_fails_closed(tmp_path):
    flask_app = make_app(tmp_path)
    flask_app.add_url_rule("/api/new-thing", "new_thing", lambda: "secret")
    client, _ = sign_up(flask_app, "u", "U")
    response = client.get("/api/new-thing")
    assert response.status_code == 500
    assert b"secret" not in response.data


# --- tokens -----------------------------------------------------------------------

@pytest.mark.parametrize("header", ["", "Bearer", "Bearer ", "Basic uid:x", "Bearer a b",
                                    "Bearer uid:"])
def test_missing_or_malformed_token_is_401_and_writes_nothing(tmp_path, header):
    flask_app = make_app(tmp_path)
    client = flask_app.test_client()
    headers = {"Authorization": header} if header else {}
    response = client.post("/api/me", json={"name": "Mallory"}, headers=headers)
    assert response.status_code == 401
    assert "error" in response.get_json()
    assert count(tmp_path / "data" / "app.db", "SELECT COUNT(*) FROM people") == 0


def test_verifier_outage_is_503(tmp_path):
    def down(_token):
        raise accounts.VerifierUnavailable()
    flask_app = app_module.create_app(tmp_path / "app.db", verifier=down)
    response = flask_app.test_client().get("/api/groups", headers={"Authorization": "Bearer t"})
    assert response.status_code == 503


def test_config_says_accounts_and_needs_no_token(tmp_path):
    response = make_app(tmp_path).test_client().get("/api/config")
    assert response.get_json() == {"demo": False, "inbox_url": None, "accounts": True}


def test_accounts_mode_is_never_on_in_a_demo_mode(tmp_path):
    for flags in ({"demo": True}, {"public_demo": True}):
        with pytest.raises(ValueError):
            app_module.create_app(tmp_path / "app.db", verifier=fake_verifier, **flags)
    assert accounts.project_from_env({"FIREBASE_PROJECT_ID": PROJECT}, demo=False) == PROJECT
    assert accounts.project_from_env({"FIREBASE_PROJECT_ID": PROJECT}, demo=True) is None
    assert accounts.project_from_env({"FIREBASE_PROJECT_ID": " "}, demo=False) is None
    assert accounts.project_from_env({}, demo=False) is None


def test_a_fresh_accounts_database_has_no_seeded_people(tmp_path):
    make_app(tmp_path)
    assert count(tmp_path / "data" / "app.db", "SELECT COUNT(*) FROM people") == 0


def test_an_old_database_gains_firebase_uid_and_seeded_people_stay_unlinked(tmp_path):
    db = tmp_path / "app.db"
    store.init_db(db)   # a Viewing-as database, seeded
    conn = sqlite3.connect(db)
    conn.execute("DROP INDEX people_firebase_uid")
    conn.execute("ALTER TABLE people DROP COLUMN firebase_uid")
    conn.commit()
    conn.close()
    flask_app = app_module.create_app(db, verifier=fake_verifier)
    assert count(db, "SELECT COUNT(*) FROM people WHERE firebase_uid IS NOT NULL") == 0
    client = signed_in(flask_app, "alex-real")
    assert client.get("/api/people").get_json() == []      # seeded people are invisible
    assert client.get("/api/groups").get_json() == []      # and so are their groups
    assert client.post("/api/me", json={"name": "Alex"}).status_code == 409   # can't claim
    assert client.post("/api/me", json={"name": "Alex P"}).status_code == 201
    with pytest.raises(sqlite3.IntegrityError):
        conn = sqlite3.connect(db)
        conn.execute("UPDATE people SET firebase_uid = 'alex-real' WHERE name = 'Blair'")


# --- /api/me ----------------------------------------------------------------------

def test_me_signs_up_once(tmp_path):
    flask_app = make_app(tmp_path)
    client = signed_in(flask_app, "kim-uid")
    missing = client.get("/api/me")
    assert missing.status_code == 404
    assert missing.get_json()["suggested_name"] == "Kim-Uid"
    first = client.post("/api/me", json={"name": "Kim"})
    assert first.status_code == 201
    again = client.post("/api/me", json={"name": "Kimberly"})   # a different name: ignored
    assert again.status_code == 200
    assert again.get_json() == first.get_json() == client.get("/api/me").get_json()
    assert count(tmp_path / "data" / "app.db", "SELECT COUNT(*) FROM people") == 1
    other = signed_in(flask_app, "kim-2")
    taken = other.post("/api/me", json={"name": "Kim"})
    assert taken.status_code == 409
    assert other.post("/api/me", json={"name": "x" * 41}).status_code == 400


def test_me_and_invites_are_off_in_viewing_as_mode(tmp_path):
    client = app_module.create_app(tmp_path / "app.db").test_client()
    assert client.get("/api/me").status_code == 404
    assert client.post("/api/invites/abc/accept").status_code == 404
    assert "accounts" not in client.get("/api/config").get_json()


# --- members and filtered lists -----------------------------------------------------

def test_lists_are_filtered(world):
    w = world
    assert [g["name"] for g in w["alex"].get("/api/groups").get_json()] == ["Tacos"]
    assert [g["name"] for g in w["sam"].get("/api/groups").get_json()] == ["Sam's"]
    assert w["nova"].get("/api/groups").get_json() == []
    assert [p["name"] for p in w["alex"].get("/api/people").get_json()] == ["Alex", "Blair"]
    assert [p["name"] for p in w["sam"].get("/api/people").get_json()] == ["Sam"]
    assert w["nova"].get("/api/people").get_json() == []
    home = w["alex"].get(f"/api/people/{w['ids']['alex']}/groups")
    assert [g["name"] for g in home.get_json()] == ["Tacos"]
    other = w["alex"].get(f"/api/people/{w['ids']['blair']}/groups")
    assert other.status_code == 404 and other.get_json() == {"error": "No such person"}


def test_a_group_can_name_only_people_you_already_share_a_group_with(world):
    w = world
    response = w["alex"].post("/api/groups", json={"name": "New",
                                                   "member_ids": [w["ids"]["alex"],
                                                                  w["ids"]["sam"]]})
    assert response.status_code == 400
    unknown = w["alex"].post("/api/groups", json={"name": "New",
                                                  "member_ids": [w["ids"]["alex"], UNKNOWN]})
    assert response.get_json()["error"].replace(str(w["ids"]["sam"]), "N") == \
        unknown.get_json()["error"].replace(str(UNKNOWN), "N")   # Sam reads as unknown
    ok = w["alex"].post("/api/groups", json={"name": "New",
                                             "member_ids": [w["ids"]["alex"], w["ids"]["blair"]]})
    assert ok.status_code == 201
    mine = w["alex"].post("/api/groups", json={"name": "Not me", "member_ids": [w["ids"]["blair"]]})
    assert mine.status_code == 403
    added = w["alex"].post(f"/api/groups/{w['gid']}/members",
                           json={"person_ids": [w["ids"]["sam"]]})
    assert added.status_code == 400


def test_members_see_and_change_their_group(world):
    w = world
    blair = w["blair"]
    assert blair.get(f"/api/groups/{w['gid']}").status_code == 200
    balances = blair.get(f"/api/groups/{w['gid']}/balances").get_json()
    assert {p["name"]: p["balance_cents"] for p in balances["people"]} == \
        {"Alex": 1000, "Blair": -1000}
    assert blair.get(f"/api/outings/{w['outing']}").status_code == 200
    assert blair.get(f"/api/settle-ups/{w['settle_up']}").status_code == 200
    assert blair.delete(f"/api/outings/{w['outing']}").status_code == 200
    assert blair.get(f"/api/groups/{w['gid']}/insights").status_code == 200
    feed = blair.get(f"/api/groups/{w['gid']}/activity").get_json()
    assert feed[-1]["text"] == "Blair joined the group"   # oldest first at the end
    assert "Alex added Tacos" in [e["text"] for e in feed]
    assert feed[0]["text"] == "Blair deleted Tacos"


# --- invites ------------------------------------------------------------------------

def test_invites(world):
    w = world
    sam = w["sam"]
    info = sam.get(f"/api/invites/{w['invite']}").get_json()
    assert info["group"]["name"] == "Tacos" and info["already_member"] is False
    first = sam.post(f"/api/invites/{w['invite']}/accept")
    assert first.status_code == 200 and first.get_json()["joined"] is True
    again = sam.post(f"/api/invites/{w['invite']}/accept")
    assert again.status_code == 200 and again.get_json()["joined"] is False
    assert count(w["db"], f"SELECT COUNT(*) FROM memberships WHERE group_id = {w['gid']}") == 3
    joined = [e["text"] for e in sam.get(f"/api/groups/{w['gid']}/activity").get_json()]
    assert joined.count("Sam joined the group") == 1
    assert sam.get(f"/api/groups/{w['gid']}").status_code == 200
    # The same link works for anyone until it expires; a bad token is 404.
    assert sam.post("/api/invites/nope/accept").status_code == 404
    assert sam.get("/api/invites/nope").status_code == 404
    # Nobody can use an invite to a group they're not in to make one.
    assert w["nova"].post(f"/api/groups/{w['gid']}/invites").status_code == 404
    assert w["nova"].post(f"/api/invites/{w['invite']}/accept").status_code == 403


def test_expired_invite_is_404_and_only_a_hash_is_stored(world):
    w = world
    conn = sqlite3.connect(w["db"])
    assert conn.execute("SELECT COUNT(*) FROM invites WHERE token_hash = ?",
                        (w["invite"],)).fetchone()[0] == 0
    conn.execute("UPDATE invites SET expires_at = '2020-01-01T00:00:00+00:00'")
    conn.commit()
    conn.close()
    response = w["sam"].post(f"/api/invites/{w['invite']}/accept")
    assert response.status_code == 404
    assert response.get_json() == {"error": "This invite link isn't valid or has expired."}
    assert w["sam"].get(f"/api/groups/{w['gid']}").status_code == 404


def test_a_full_group_refuses_an_invite(tmp_path):
    flask_app = make_app(tmp_path)
    owner, owner_id = sign_up(flask_app, "o", "Owner")
    gid = owner.post("/api/groups", json={"name": "Big", "member_ids": [owner_id]}).get_json()["id"]
    for n in range(app_module.MAX_MEMBERS - 1):
        join(owner, gid, sign_up(flask_app, f"p{n}", f"P{n}")[0])
    late, _ = sign_up(flask_app, "late", "Late")
    token = owner.post(f"/api/groups/{gid}/invites").get_json()["token"]
    assert late.post(f"/api/invites/{token}/accept").status_code == 409


# --- the inbox ----------------------------------------------------------------------

def test_inbox_is_off_in_accounts_mode_and_on_in_viewing_as_mode(tmp_path, service):
    accounts_app = app_module.create_app(tmp_path / "a" / "app.db", service_url=service.url,
                                         inbox_through_app=True, verifier=fake_verifier)
    assert accounts_app.test_client().get("/inbox").status_code == 404
    assert signed_in(accounts_app, "u").get("/inbox").status_code == 404
    viewing = app_module.create_app(tmp_path / "v" / "app.db", service_url=service.url,
                                    inbox_through_app=True)
    assert viewing.test_client().get("/inbox").status_code == 200


# --- exactly once, signed in ----------------------------------------------------------

def sushi_crew(flask_app):
    """The owner's group fixture's cast as real accounts, joined by invite."""
    names = sorted({p for o in GROUP_FIXTURE["outings"] for r in o["receipts"]
                    for p in [r["payer"], *[n for i in r.get("items", []) for n in i["shared_by"]],
                              *r.get("split_evenly_among", [])]})
    clients, ids = {}, {}
    for name in names:
        clients[name], ids[name] = sign_up(flask_app, f"{name.lower()}-uid", name)
    alex = clients["Alex"]
    gid = alex.post("/api/groups", json={"name": "Sushi crew", "member_ids": [ids["Alex"]]}) \
        .get_json()["id"]
    for name in names:
        if name != "Alex":
            join(alex, gid, clients[name])
    for outing in GROUP_FIXTURE["outings"]:
        body = {"title": outing["title"],
                "receipts": [api_receipt(r, ids) for r in outing["receipts"]]}
        assert clients["Blair"].post(f"/api/groups/{gid}/outings", json=body).status_code == 201
    return clients, gid


def approve(client, gid, key):
    outings = [o["id"] for o in client.get(f"/api/groups/{gid}").get_json()["outings"]]
    return client.post(f"/api/groups/{gid}/settle-ups",
                       json={"client_key": key, "outing_ids": outings})


def service_rows(service):
    return [(payer, payee, amount) for _key, payer, payee, amount in service.rows()]


def test_window_c_crash_and_resume_send_each_payment_once(tmp_path, service, monkeypatch):
    """A member's Approve, the runner killed in window C (after the service
    recorded payment 3, before the runner wrote it down), then Resume: each
    payment reaches the service exactly once. The crash control is a demo
    feature, so the test arms the runner's environment itself, for the first
    start only, the way the demo does."""
    flask_app = make_app(tmp_path, service)
    clients, gid = sushi_crew(flask_app)
    starts = []
    real_runner_env = settleup.runner_env

    def armed_once(crash_on_step=None):
        env = real_runner_env(crash_on_step)   # crash variables stripped, as always
        if not starts:
            env.update(CRASH_AT="after_effect", CRASH_ON_STEP="3")
        starts.append(env)
        return env

    monkeypatch.setattr(settleup, "runner_env", armed_once)
    drew = clients["Drew"]
    created = approve(drew, gid, "accounts-key")
    assert created.status_code == 201
    sid = created.get_json()["id"]
    flask_app.runners.wait_all()
    view = drew.get(f"/api/settle-ups/{sid}").get_json()
    assert view["state"] == "interrupted"
    assert [p["status"] for p in view["payments"]][:3] == ["delivered", "delivered", "unconfirmed"]
    assert len(service.rows()) == 3   # payment 3 was recorded: window C
    assert clients["Alex"].post(f"/api/settle-ups/{sid}/resume").status_code == 202
    flask_app.runners.wait_all()
    done = drew.get(f"/api/settle-ups/{sid}").get_json()
    assert done["state"] == "completed"
    assert Counter(service_rows(service)) == Counter(EXPECTED_ROWS)
    assert len(service.rows()) == len(EXPECTED_ROWS)
    assert "REPLAY" in service.log()
    assert len(starts) == 2


def test_double_submitted_approve_creates_one_settle_up(tmp_path, service):
    flask_app = make_app(tmp_path, service)
    clients, gid = sushi_crew(flask_app)
    results = []
    threads = [threading.Thread(target=lambda: results.append(
        approve(clients["Casey"], gid, "same-key").status_code)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    flask_app.runners.wait_all()
    assert sorted(results) == [200, 200, 200, 201]
    assert count(tmp_path / "data" / "app.db", "SELECT COUNT(*) FROM settle_ups") == 1
    assert Counter(service_rows(service)) == Counter(EXPECTED_ROWS)


# --- the real library, on emulator-style tokens ---------------------------------------

def emulator_token(**claims):
    def b64(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()
    now = int(time.time())
    payload = {"iss": f"https://securetoken.google.com/{PROJECT}", "aud": PROJECT,
               "sub": "emu-uid", "iat": now, "exp": now + 3600, "auth_time": now,
               "email": "emu@example.com", "name": "Emu"}
    payload.update(claims)
    return f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64(payload)}."


def test_firebase_admin_verifies_emulator_tokens_offline(tmp_path, monkeypatch):
    pytest.importorskip("firebase_admin")
    monkeypatch.setenv(accounts.EMULATOR_VAR, "127.0.0.1:9099")   # nothing listens there
    verify = accounts.firebase_verifier(PROJECT)
    assert verify(emulator_token()) == {"uid": "emu-uid", "email": "emu@example.com",
                                        "name": "Emu"}
    for bad in (emulator_token(aud="other-project"),
                emulator_token(iss="https://securetoken.google.com/other-project"),
                emulator_token(exp=int(time.time()) - 10),   # the library skips this check
                emulator_token(sub=""), "not-a-jwt"):
        with pytest.raises(accounts.InvalidToken):
            verify(bad)
    flask_app = app_module.create_app(tmp_path / "app.db", verifier=verify)
    client = flask_app.test_client()
    client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {emulator_token()}"
    assert client.post("/api/me", json={"name": "Emu"}).status_code == 201
    assert client.get("/api/me").get_json()["name"] == "Emu"
    expired = flask_app.test_client().get(
        "/api/me", headers={"Authorization": f"Bearer {emulator_token(exp=1)}"})
    assert expired.status_code == 401
