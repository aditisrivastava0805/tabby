"""P5: GET /api/people/<id>/requests, "Requests to you": the delivered payment
requests where the person owes, from real (non-seeded) settle-ups.

The expected rows are the owner's group fixture (worked out by hand), so
nothing here recomputes money."""

import pytest

import store
from test_accounts import make_app as make_accounts_app, sign_up, signed_in
from test_app import people_ids
from test_balances import GROUP_FIXTURE, post_group_fixture
from test_settle_up import DREW_TO_ALEX, approve, finish, make_app

EXPECTED = GROUP_FIXTURE["expected"]["payments"]


def requests_of(client, person_id):
    response = client.get(f"/api/people/{person_id}/requests")
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def test_each_person_sees_their_own_fixture_payment(tmp_path, service):
    flask_app, client = make_app(tmp_path, service)
    ids = people_ids(client)
    gid = post_group_fixture(client)
    sid = approve(client, gid).get_json()["id"]
    finish(flask_app, client, sid)
    for position, expected in enumerate(EXPECTED, start=1):
        got = requests_of(client, ids[expected["payer"]])
        assert len(got) == 1
        assert got[0]["amount_cents"] == expected["amount_cents"]
        assert got[0]["payee"] == {"id": ids["Alex"], "name": "Alex"}
        assert got[0]["group"] == {"id": gid, "name": "Sushi crew"}
        assert (got[0]["settle_up_id"], got[0]["position"], got[0]["paid"]) == (sid, position, False)
        assert got[0]["created_at"]
    assert requests_of(client, ids["Alex"]) == []   # Alex is owed, never asked


def test_undelivered_left_out_until_resume_then_paid_flag(tmp_path, service):
    flask_app, client = make_app(tmp_path, service, demo=True)
    ids = people_ids(client)
    gid = post_group_fixture(client)
    sid = approve(client, gid, crash_on_step=DREW_TO_ALEX).get_json()["id"]
    finish(flask_app, client, sid)
    assert requests_of(client, ids["Drew"]) == []          # window C: IN_PROGRESS, not delivered
    assert len(requests_of(client, ids["Blair"])) == 1     # payment 1 was delivered
    assert client.post(f"/api/settle-ups/{sid}/resume").status_code == 202
    finish(flask_app, client, sid)
    assert requests_of(client, ids["Drew"])[0]["amount_cents"] == 2122
    assert client.put(f"/api/settle-ups/{sid}/payments/{DREW_TO_ALEX}/paid").status_code == 200
    assert requests_of(client, ids["Drew"])[0]["paid"] is True
    assert requests_of(client, ids["Casey"])[0]["paid"] is False


def test_newest_settle_up_first_then_position(tmp_path, service):
    flask_app, client = make_app(tmp_path, service)
    ids = people_ids(client)
    gid = post_group_fixture(client, GROUP_FIXTURE["outings"][:1])
    first = approve(client, gid, key="a").get_json()["id"]
    finish(flask_app, client, first)
    post_group_fixture(client, GROUP_FIXTURE["outings"][1:])
    second = approve(client, gid, key="b").get_json()["id"]
    finish(flask_app, client, second)
    ids_seen = [(r["settle_up_id"], r["position"]) for p in ids
                for r in requests_of(client, ids[p])]
    for person in ids:
        mine = requests_of(client, ids[person])
        assert mine == sorted(mine, key=lambda r: (-r["settle_up_id"], r["position"]))
    assert ids_seen   # something was sent


def test_seeded_settle_ups_are_left_out(tmp_path):
    flask_app, client = make_app(tmp_path)
    ids = people_ids(client)
    gid = post_group_fixture(client)
    conn = store.connect(tmp_path / "data" / "app.db")
    outing = [o["id"] for o in client.get(f"/api/groups/{gid}").get_json()["outings"]][0]
    with store.transaction(conn):
        store.insert_settle_up(conn, gid, [outing], "seed", "{}", '{"receipts": []}', 1, None,
                               seeded=True)
    conn.close()
    assert requests_of(client, ids["Blair"]) == []


def test_unknown_person_is_404_in_viewing_as_mode(tmp_path):
    _app, client = make_app(tmp_path)
    assert client.get("/api/people/999999/requests").status_code == 404


def test_accounts_mode_self_only(tmp_path, service):
    flask_app = make_accounts_app(tmp_path, service)
    alex, alex_id = sign_up(flask_app, "alex-uid", "Alex")
    blair, blair_id = sign_up(flask_app, "blair-uid", "Blair")
    sam, sam_id = sign_up(flask_app, "sam-uid", "Sam")
    gid = alex.post("/api/groups", json={"name": "Tacos", "member_ids": [alex_id]}).get_json()["id"]
    token = alex.post(f"/api/groups/{gid}/invites").get_json()["token"]
    assert blair.post(f"/api/invites/{token}/accept").status_code == 200
    receipt = {"label": "Bill", "payer_id": alex_id, "kind": "even", "total_cents": 2000,
               "split_evenly_among": [alex_id, blair_id]}
    assert alex.post(f"/api/groups/{gid}/outings",
                     json={"title": "Tacos", "receipts": [receipt]}).status_code == 201
    sid = approve(alex, gid).get_json()["id"]
    flask_app.runners.wait_all()
    assert alex.get(f"/api/settle-ups/{sid}").get_json()["state"] == "completed"

    mine = requests_of(blair, blair_id)
    assert [(r["amount_cents"], r["payee"]["name"]) for r in mine] == [(1000, "Alex")]
    assert requests_of(alex, alex_id) == []
    # a stranger, a real person and an unknown id all get the same 404
    real = sam.get(f"/api/people/{blair_id}/requests")
    unknown = sam.get("/api/people/999999/requests")
    assert real.status_code == unknown.status_code == 404
    assert real.get_json() == unknown.get_json()
    assert flask_app.test_client().get(f"/api/people/{blair_id}/requests").status_code == 401
    assert signed_in(flask_app, "nobody").get(f"/api/people/{blair_id}/requests").status_code == 404
