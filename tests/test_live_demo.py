"""P4: the live demo. The inbox through the app, public demo mode, and the
nightly-reset supervisor (live_demo.py).

The proxy tests run the real mock service as a subprocess (conftest's
`service`). The supervisor test runs live_demo.py itself as a subprocess with a
short reset interval, so the reset is a real stop and start of the app.
"""

import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pytest

import app as app_module
import live_demo
from conftest import free_port
from test_app import viewing_as
from test_balances import GROUP_FIXTURE, post_group_fixture
from test_scan_api import FakeScanner
from test_settle_up import approve, finish, service_rows

ROOT = Path(__file__).resolve().parent.parent
EXPECTED_ROWS = [(p["payer"], p["payee"], p["amount_cents"])
                 for p in GROUP_FIXTURE["expected"]["payments"]]


def make(tmp_path, service=None, **kwargs):
    flask_app = app_module.create_app(tmp_path / "data" / "app.db",
                                      service_url=service.url if service else None, **kwargs)
    return flask_app, viewing_as(flask_app.test_client())


def service_inbox(service):
    with urllib.request.urlopen(service.url + "/inbox", timeout=5) as r:
        return r.status, r.headers["Content-Type"], r.read()


# --- the inbox through the app ------------------------------------------------------

def test_inbox_through_the_app_is_the_services_page_unchanged(tmp_path, service):
    _app, client = make(tmp_path, service, inbox_through_app=True)
    status, content_type, body = service_inbox(service)
    response = client.get("/inbox")
    assert (response.status_code, response.content_type, response.data) \
        == (status, content_type, body)
    assert b'<meta http-equiv="refresh" content="2">' in response.data   # reloads /inbox
    assert response.headers["Cache-Control"] == "no-store"


def test_inbox_through_the_app_ignores_a_query(tmp_path, service):
    """The service answers 404 to /inbox?x=1; the proxy only ever asks for /inbox."""
    _app, client = make(tmp_path, service)
    assert client.get("/inbox?x=1").data == service_inbox(service)[2]


def test_inbox_through_the_app_shows_a_settle_up(tmp_path, service):
    flask_app, client = make(tmp_path, service, inbox_through_app=True)
    gid = post_group_fixture(client)
    finish(flask_app, client, approve(client, gid).get_json()["id"])
    page = client.get("/inbox").get_data(as_text=True)
    assert "Alex received" in page and "Dedup: ON" in page and "DUPLICATE" not in page


def test_inbox_with_the_service_down_is_502(tmp_path, service):
    _app, client = make(tmp_path, service)
    service.kill()
    response = client.get("/inbox")
    assert response.status_code == 502
    assert response.content_type.startswith("text/plain")
    assert "isn't answering" in response.get_data(as_text=True)


def test_inbox_without_a_service_is_502(tmp_path):
    _app, client = make(tmp_path)
    assert client.get("/inbox").status_code == 502


@pytest.mark.parametrize("method", ["post", "put", "delete", "patch"])
def test_inbox_is_read_only(tmp_path, service, method):
    _app, client = make(tmp_path, service)
    assert getattr(client, method)("/inbox").status_code == 405


@pytest.mark.parametrize("path", ["/inbox/", "/payment-requests", "/inbox/x"])
def test_no_other_service_path_is_exposed(tmp_path, service, path):
    """Anything else is the frontend (or 404), never the service."""
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "index.html").write_text("<p>app</p>")
    _app, client = make(tmp_path, service, dist_dir=tmp_path / "dist")
    assert client.get(path).data == b"<p>app</p>"
    assert client.post(path).status_code == 405


def test_inbox_links_name_the_app_when_it_proxies(tmp_path, service):
    flask_app, client = make(tmp_path, service, demo=True, inbox_through_app=True)
    assert client.get("/api/config").get_json() == {"demo": True, "inbox_url": "/inbox"}
    gid = post_group_fixture(client)
    view = finish(flask_app, client, approve(client, gid).get_json()["id"])
    assert view["inbox_url"] == "/inbox"


def test_python_app_py_proxies_the_inbox():
    """main() always passes inbox_through_app=True: the phone fix is for everyone."""
    source = (ROOT / "app.py").read_text()
    assert "inbox_through_app=True" in source.split("def main():")[1]


# --- public demo mode ---------------------------------------------------------------

def test_public_demo_config(tmp_path, service):
    _app, client = make(tmp_path, service, public_demo=True, inbox_through_app=True)
    assert client.get("/api/config").get_json() == {
        "demo": True, "inbox_url": "/inbox", "public_demo": True}


def test_without_public_demo_config_has_no_flag(tmp_path, service):
    _app, client = make(tmp_path, service, demo=True)
    assert "public_demo" not in client.get("/api/config").get_json()


def test_public_demo_hides_scanning_even_with_a_scanner(tmp_path):
    _app, client = make(tmp_path, scanner=FakeScanner(), public_demo=True)
    assert client.get("/api/scan").get_json() == {"scanner": None}
    response = client.post("/api/scan", data=b"\xff\xd8 not a photo",
                           content_type="image/jpeg")
    assert response.status_code in (413, 503)   # never reaches a scanner


def test_public_demo_limits_request_size(tmp_path, service):
    _app, client = make(tmp_path, service, public_demo=True)
    big = json.dumps({"name": "x" * (300 * 1024), "member_ids": [1]})
    response = client.post("/api/groups", data=big, content_type="application/json")
    assert response.status_code == 413
    assert response.get_json() == {"error": "That request is too big for this demo."}
    # A normal outing is far under the limit.
    assert post_group_fixture(client)


def test_public_demo_crash_resume_sends_each_payment_once(tmp_path, service):
    """The crash chip is the point of the public demo: window C, then Resume."""
    flask_app, client = make(tmp_path, service, public_demo=True, inbox_through_app=True)
    gid = post_group_fixture(client)
    sid = approve(client, gid, crash_on_step=3).get_json()["id"]
    view = finish(flask_app, client, sid)
    assert view["state"] == "interrupted"
    assert len(service_rows(service)) == 3   # payment 3 was recorded, its completion wasn't
    assert client.post(f"/api/settle-ups/{sid}/resume").status_code == 202
    view = finish(flask_app, client, sid)
    assert view["state"] == "completed"
    assert service_rows(service) == EXPECTED_ROWS
    assert max(Counter(key for key, *_ in service.rows()).values()) == 1
    assert "DUPLICATE" not in client.get("/inbox").get_data(as_text=True)


# --- the supervisor -----------------------------------------------------------------

def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def test_next_reset_is_the_next_reset_hour_in_utc():
    assert live_demo.next_reset(utc(2026, 12, 19, 3, 59), 4, None) == utc(2026, 12, 19, 4)
    assert live_demo.next_reset(utc(2026, 12, 19, 4, 0), 4, None) == utc(2026, 12, 20, 4)
    assert live_demo.next_reset(utc(2026, 12, 19, 23, 0), 4, None) == utc(2026, 12, 20, 4)
    assert live_demo.next_reset(utc(2026, 12, 31, 5, 0), 0, None) == utc(2027, 1, 1, 0)


def test_reset_every_overrides_the_hour():
    assert live_demo.next_reset(utc(2026, 12, 19, 3, 0), 4, 30) == utc(2026, 12, 19, 3, 0, 30)


def test_settings_defaults_and_port():
    assert live_demo.settings({}) == ("0.0.0.0", 8000, 8001, 10, None)
    assert live_demo.settings({"PORT": "10000", "RESET_HOUR_UTC": "7"}) \
        == ("0.0.0.0", 10000, 8001, 7, None)
    assert live_demo.settings({"PORT": "8001"})[2] == 8002   # the service moves aside


@pytest.mark.parametrize("env", [{"PORT": "abc"}, {"PORT": "0"}, {"RESET_HOUR_UTC": "24"},
                                 {"RESET_EVERY_SECONDS": "1"}])
def test_bad_settings_stop_startup(env):
    with pytest.raises(SystemExit):
        live_demo.settings(env)


def get_json(url):
    with urllib.request.urlopen(url, timeout=5) as r:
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


def test_supervisor_resets_and_stops_cleanly(tmp_path):
    """live_demo.py with a 6 s reset: a test outing is gone after the reset,
    the seed and the Roommates history are back, and SIGTERM stops the app,
    the service and any runner (the whole process group)."""
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    data = ROOT / "data"
    env = {**os.environ, "PORT": str(port), "HOST": "127.0.0.1", "RESET_EVERY_SECONDS": "6"}
    # The supervisor resets the app's default data folder, so give it a copy of
    # the repo's code to run in: never the developer's own data/.
    work = tmp_path / "repo"
    work.mkdir()
    for path in ROOT.glob("*.py"):
        (work / path.name).write_bytes(path.read_bytes())
    (work / "tests").symlink_to(ROOT / "tests")
    (work / "frontend").symlink_to(ROOT / "frontend")
    assert not (work / "data").exists() and data != work / "data"

    log = open(tmp_path / "live_demo.log", "w")
    proc = subprocess.Popen([sys.executable, str(work / "live_demo.py")], env=env,
                            stdout=log, stderr=subprocess.STDOUT)
    try:
        config = wait_for(lambda: get_json(base + "/api/config"))
        assert config["public_demo"] is True
        groups = {g["name"]: g["id"] for g in get_json(base + "/api/groups")}
        assert {"Sushi crew", "Weekend trip", "Pizza night", "Roommates"} <= set(groups)
        people = {p["name"]: p["id"] for p in get_json(base + "/api/people")}
        body = json.dumps({"title": "Before the reset", "receipts": [
            {"label": "Coffee", "payer_id": people["Alex"], "kind": "even", "total_cents": 900,
             "split_evenly_among": [people["Alex"], people["Blair"]]}]}).encode()
        request = urllib.request.Request(
            f"{base}/api/groups/{groups['Sushi crew']}/outings", data=body, method="POST",
            headers={"Content-Type": "application/json", "X-Viewer-Id": str(people["Alex"])})
        with urllib.request.urlopen(request, timeout=5) as r:
            assert r.status == 201
        titles = lambda: [o["title"] for o in
                          get_json(f"{base}/api/groups/{groups['Sushi crew']}")["outings"]]
        assert titles() == ["Before the reset"]

        wait_for(lambda: "nightly reset" in (tmp_path / "live_demo.log").read_text())
        wait_for(lambda: titles() == [])   # the app is back, fresh
        assert "Roommates" in {g["name"] for g in get_json(base + "/api/groups")}
        assert urllib.request.urlopen(base + "/inbox", timeout=5).status == 200
        assert subprocess.run([sys.executable, str(work / "live_demo.py"), "--check"],
                              env=env).returncode == 0
    finally:
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=20) == 0
        log.close()
    text = (tmp_path / "live_demo.log").read_text()
    assert text.count("app started fresh") >= 2
    assert "its service and runners are gone" in text
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(base + "/api/config", timeout=2)
