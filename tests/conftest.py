import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SERVICE = ROOT / "service.py"
RUNNER = ROOT / "runner.py"

# Let tests import split.py from the repo root.
sys.path.insert(0, str(ROOT))


def pytest_addoption(parser):
    parser.addoption(
        "--run-slow", action="store_true",
        help="also run tests marked slow (the full crash grid); CI runs them",
    )


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: long-running; deselected unless --run-slow")


def pytest_collection_modifyitems(config, items):
    """Deselect (not skip) slow tests by default, so `-rs` lists no skip for them."""
    if config.getoption("--run-slow"):
        return
    slow = [item for item in items if "slow" in item.keywords]
    if slow:
        config.hook.pytest_deselected(items=slow)
        items[:] = [item for item in items if "slow" not in item.keywords]


class ServiceProcess:
    """The mock service running as a real subprocess with its own DB file."""

    def __init__(self, tmp_path, no_dedup=False):
        self.no_dedup = no_dedup
        self.db_path = tmp_path / "service.db"
        self.log_path = tmp_path / "service.log"
        self.proc = None
        self.url = None

    def start(self):
        port = free_port()
        self.url = f"http://127.0.0.1:{port}"
        log = open(self.log_path, "a")
        args = [sys.executable, str(SERVICE), "--db", str(self.db_path), "--port", str(port)]
        if self.no_dedup:
            args.append("--no-dedup")
        self.proc = subprocess.Popen(
            args,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        log.close()
        wait_until_listening(port, self.proc)

    def kill(self):
        """Hard kill: no cleanup code runs in the service."""
        if self.proc is not None:
            self.proc.kill()
            self.proc.wait()
            self.proc = None

    def log(self):
        return self.log_path.read_text()

    def rows(self):
        """Payment requests recorded by the service, read straight from its DB."""
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute(
                "SELECT idempotency_key, payer, payee, amount_cents"
                " FROM payment_requests ORDER BY id"
            ).fetchall()
        finally:
            conn.close()

    def count_payment_requests(self):
        return len(self.rows())


def run_runner(db, event_file, service_url, timeout=None, env=None):
    """Run the runner as a real subprocess. Returns the CompletedProcess.

    `env` adds environment variables, e.g. {"CRASH_AT": "after_effect"}. Crash
    variables from the surrounding shell are always removed first.
    """
    full_env = {k: v for k, v in os.environ.items() if k not in ("CRASH_AT", "CRASH_ON_STEP")}
    full_env.update(env or {})
    args = [
        sys.executable, str(RUNNER),
        "--db", str(db),
        "--event", str(event_file),
        "--service-url", service_url,
    ]
    if timeout is not None:
        args += ["--timeout", str(timeout)]
    return subprocess.run(args, capture_output=True, text=True, timeout=30, env=full_env)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_until_listening(port, proc, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("service exited during startup")
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("service did not start listening in time")


@pytest.fixture
def service(tmp_path):
    svc = ServiceProcess(tmp_path)
    svc.start()
    yield svc
    svc.kill()


@pytest.fixture
def no_dedup_service(tmp_path):
    """The real service started with --no-dedup (the negative control)."""
    svc = ServiceProcess(tmp_path, no_dedup=True)
    svc.start()
    yield svc
    svc.kill()


class StubService:
    """A fake service for answers the real one never gives (5xx, 4xx, slow, wrong echo).

    Set `status` and `body` for the reply, or `delay` to answer late.
    """

    def __init__(self):
        self.status = 200
        self.body = "{}"
        self.delay = 0
        self.requests = 0
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                stub.requests += 1
                time.sleep(stub.delay)
                data = stub.body.encode()
                try:
                    self.send_response(stub.status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass  # the client gave up (timeout test)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def stub_service():
    stub = StubService()
    yield stub
    stub.close()
