"""P5: the product server's startup pieces.

Auto-resume is tested with real processes: a settle-up is crashed in window C
(a real os._exit(7) in the runner), the app is stopped, and a second app
started with --resume-on-start (the part of --product that needs no Firebase)
must finish it, with exactly one payment request per payment in service.db."""

import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

import app as app_module
from conftest import free_port
from test_accounts import fake_verifier
from test_app import people_ids

ROOT = Path(__file__).resolve().parent.parent


# --- create_app(product=True) -------------------------------------------------------

def product_client(tmp_path, scanner=None):
    flask_app = app_module.create_app(tmp_path / "data" / "app.db", verifier=fake_verifier,
                                      product=True, scanner=scanner)
    client = flask_app.test_client()
    client.environ_base["HTTP_AUTHORIZATION"] = "Bearer uid:alex"
    return client


class FakeScanner:
    name = "fake"


def test_product_has_no_demo_features(tmp_path):
    client = product_client(tmp_path, scanner=FakeScanner())
    config = client.get("/api/config").get_json()
    assert not config.get("demo") and "public_demo" not in config
    assert config["accounts"] is True or config.get("accounts")
    assert client.get("/inbox").status_code == 404
    assert client.get("/api/scan").get_json() == {"scanner": None}   # scanning off even with a scanner


def test_product_request_limit_does_not_say_demo(tmp_path):
    client = product_client(tmp_path)
    client.post("/api/me", json={"name": "Alex"})
    response = client.post("/api/groups", data=b"x" * (300 * 1024),
                           content_type="application/json")
    assert response.status_code == 413
    assert response.get_json() == {"error": "That request is too big."}


# --- the command line ---------------------------------------------------------------

def run_app(*args, env=None):
    base = {k: v for k, v in os.environ.items() if not k.startswith("FIREBASE")}
    return subprocess.run([sys.executable, str(ROOT / "app.py"), *args],
                          env={**base, **(env or {})}, capture_output=True, text=True, timeout=20)


def test_product_needs_accounts_mode():
    result = run_app("--product")
    assert result.returncode == 2
    for name in ("FIREBASE_PROJECT_ID", "FIREBASE_API_KEY", "FIREBASE_AUTH_DOMAIN"):
        assert name in result.stderr


@pytest.mark.parametrize("flag", ["--demo", "--demo-slow", "--public-demo", "--reset"])
def test_product_refuses_demo_flags_and_reset(flag):
    result = run_app("--product", flag, env={"FIREBASE_PROJECT_ID": "demo-tabby"})
    assert result.returncode == 2
    assert flag in result.stderr


# --- auto-resume ----------------------------------------------------------------------

def start_app(data, port, service_port, *flags, log):
    return subprocess.Popen(
        [sys.executable, str(ROOT / "app.py"), "--db", str(data / "app.db"), "--port", str(port),
         "--service-port", str(service_port), *flags],
        stdout=log, stderr=subprocess.STDOUT, start_new_session=True)


def call(base, path, method="GET", body=None, viewer=None):
    headers = {"Content-Type": "application/json"}
    if viewer:
        headers["X-Viewer-Id"] = str(viewer)
    request = urllib.request.Request(
        base + path, method=method, headers=headers,
        data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(request, timeout=5) as r:
        return json.loads(r.read())


def wait_for(predicate, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = predicate()
            if value:
                return value
        except (OSError, ValueError):
            pass
        time.sleep(0.2)
    raise TimeoutError("condition never held")


def stop(proc):
    os.killpg(proc.pid, signal.SIGTERM)
    proc.wait(timeout=20)


def service_rows(data):
    conn = sqlite3.connect(data / "service.db")
    try:
        return (conn.execute("SELECT idempotency_key, payer, payee, amount_cents"
                             " FROM payment_requests").fetchall(),
                conn.execute("SELECT COUNT(*) FROM idempotency_keys").fetchone()[0])
    finally:
        conn.close()


def test_auto_resume_finishes_a_window_c_settle_up_exactly_once(tmp_path):
    data = tmp_path / "data"
    port, service_port = free_port(), free_port()
    base = f"http://127.0.0.1:{port}"
    logs = tmp_path / "logs.txt"
    log = open(logs, "w")

    first = start_app(data, port, service_port, "--demo", log=log)
    try:
        wait_for(lambda: call(base, "/api/config"))
        ids = {p["name"]: p["id"] for p in call(base, "/api/people")}
        alex = ids["Alex"]
        gid = next(g["id"] for g in call(base, "/api/groups") if g["name"] == "Sushi crew")
        outing = call(base, f"/api/groups/{gid}/outings", "POST", viewer=alex, body={
            "title": "Dinner", "receipts": [{
                "label": "Bill", "payer_id": alex, "kind": "even", "total_cents": 3000,
                "split_evenly_among": [alex, ids["Blair"], ids["Casey"]]}]})
        view = call(base, f"/api/groups/{gid}/settle-ups", "POST", viewer=alex, body={
            "client_key": "k1", "outing_ids": [outing["id"]], "crash_on_step": 2})
        sid, count = view["id"], view["payment_count"]
        assert count == 2
        interrupted = wait_for(lambda: call(base, f"/api/settle-ups/{sid}")["state"] == "interrupted")
        assert interrupted
        assert "demo crash" in call(base, f"/api/settle-ups/{sid}")["message"]
    finally:
        stop(first)
    # Window C: the service recorded payment 2, the runner died before saving it.
    assert len(service_rows(data)[0]) == 2

    second = start_app(data, port, service_port, "--resume-on-start", log=log)
    try:
        wait_for(lambda: call(base, f"/api/settle-ups/{sid}")["state"] == "completed")
        rows, keys = service_rows(data)
        assert len(rows) == count == keys
        assert len({r[0] for r in rows}) == count   # no duplicate token
        assert f"AUTO-RESUME: settle-up {sid} (group {gid})" in logs.read_text()
    finally:
        stop(second)

    # Nothing unfinished now: a third start resumes nothing and sends nothing.
    before = logs.read_text().count("AUTO-RESUME")
    third = start_app(data, port, service_port, "--resume-on-start", log=log)
    try:
        wait_for(lambda: call(base, "/api/config"))
        time.sleep(1)
        assert call(base, f"/api/settle-ups/{sid}")["state"] == "completed"
    finally:
        stop(third)
        log.close()
    assert logs.read_text().count("AUTO-RESUME") == before
    assert len(service_rows(data)[0]) == count


def test_resume_unfinished_skips_completed_and_seeded(tmp_path, service):
    from test_settle_up import approve, finish, make_app
    from test_balances import post_group_fixture
    flask_app, client = make_app(tmp_path, service)
    gid = post_group_fixture(client)
    sid = approve(client, gid).get_json()["id"]
    finish(flask_app, client, sid)
    assert flask_app.resume_unfinished() == []   # completed: never restarted
    flask_app.runners.wait_all()
    assert len(service.rows()) == 6


def test_resume_unfinished_never_starts_a_seeded_settle_up(tmp_path, service):
    import store
    from test_settle_up import make_app
    from test_balances import post_group_fixture
    flask_app, client = make_app(tmp_path, service)
    gid = post_group_fixture(client)
    outing = client.get(f"/api/groups/{gid}").get_json()["outings"][0]["id"]
    conn = store.connect(tmp_path / "data" / "app.db")
    with store.transaction(conn):
        store.insert_settle_up(conn, gid, [outing], "seed", "{}", '{"receipts": []}', 1, None,
                               seeded=True)
    conn.close()
    assert flask_app.resume_unfinished() == []
    assert service.rows() == []
