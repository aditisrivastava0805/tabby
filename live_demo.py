"""Run the public live demo (P4): `app.py --public-demo`, reset every night.

    python live_demo.py           # what the container runs
    python live_demo.py --check   # health check: exit 0 if the app answers

A small supervisor, standard library only. It starts the app with --reset
(so every start is a fresh demo: the base seed plus the Roommates history,
decisions 58 and 96), and once a day at RESET_HOUR_UTC it stops the app
cleanly and starts it again with --reset. A host restarting the container
gives a fresh demo too.

Stopping cleanly matters because of runner.py (docs/limitations.md: a
hard-killed app leaves its runner child running for a moment). The app gets
SIGTERM, so it exits normally and stops the mock service (decision 80). A
runner that was mid-send then can't reach the service and exits (code 3).
The app runs in its own process group, and nothing is reset until that whole
group is gone: no runner, no service. Only then is the data deleted.

Environment:
  PORT                 port to listen on (default 8000; most hosts set it)
  HOST                 address to bind (default 0.0.0.0)
  RESET_HOUR_UTC       hour of the nightly reset, 0-23, in UTC (default 10: 2 AM Pacific, 5 AM Eastern)
  RESET_EVERY_SECONDS  reset every N seconds instead (testing the reset)
"""

import os
import signal
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_STOP_SECONDS = 6    # waitress finishes requests in flight, the app stops the service
DRAIN_SECONDS = 3       # then any runner left in the group exits on its own
RESTART_BACKOFF = (1, 2, 5, 10, 30)   # seconds before restarting an app that died


def settings(env):
    """(host, port, service_port, reset_hour, reset_every) from the environment."""
    def number(name, default, low, high):
        raw = env.get(name, "").strip()
        if not raw:
            return default
        if not raw.isdigit() or not low <= int(raw) <= high:
            sys.exit(f"{name} must be a whole number from {low} to {high}, not {raw!r}")
        return int(raw)
    port = number("PORT", 8000, 1, 65535)
    reset_hour = number("RESET_HOUR_UTC", 10, 0, 23)
    reset_every = number("RESET_EVERY_SECONDS", None, 5, 7 * 24 * 3600)
    service_port = 8001 if port != 8001 else 8002   # internal, 127.0.0.1 only
    return env.get("HOST", "0.0.0.0"), port, service_port, reset_hour, reset_every


def next_reset(now, reset_hour, reset_every):
    """The next reset time after `now` (an aware UTC datetime)."""
    if reset_every:
        return now + timedelta(seconds=reset_every)
    due = now.replace(hour=reset_hour, minute=0, second=0, microsecond=0)
    return due if due > now else due + timedelta(days=1)


def log(message):
    print(f"[live_demo {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z] {message}", flush=True)


def start_app(host, port, service_port):
    args = [sys.executable, str(ROOT / "app.py"), "--public-demo", "--reset",
            "--host", host, "--port", str(port), "--service-port", str(service_port)]
    # A new session makes the app the leader of its own process group; the
    # service and every runner it starts join that group.
    return subprocess.Popen(args, cwd=ROOT, start_new_session=True)


def group_alive(pgid):
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:   # a pid reused by someone else's group: not ours
        return False


def reap():
    """In a container this script is PID 1, so the app's orphaned children
    (a runner still sending when the app exited) become ours to reap."""
    while True:
        try:
            pid, _status = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if pid == 0:
            return


def wait_for_group(pgid, seconds):
    deadline = time.monotonic() + seconds
    while group_alive(pgid):
        reap()
        if time.monotonic() > deadline:
            return False
        time.sleep(0.1)
    return True


def stop_app(proc):
    """Stop the app cleanly, then wait until its whole process group is gone."""
    pgid = proc.pid   # start_new_session: the group id is the app's pid
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=APP_STOP_SECONDS)
        except subprocess.TimeoutExpired:
            log("the app didn't stop in time; killing it")
            proc.kill()
            proc.wait()
    if not wait_for_group(pgid, DRAIN_SECONDS):
        log("a child of the app is still running; killing it before the reset")
        try:
            os.killpg(pgid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        wait_for_group(pgid, 5)
    log(f"the app stopped (exit {proc.returncode}); its service and runners are gone")


def check(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/config", timeout=3) as r:
            return 0 if r.status == 200 else 1
    except OSError:
        return 1


def main():
    host, port, service_port, reset_hour, reset_every = settings(os.environ)
    if sys.argv[1:] == ["--check"]:
        sys.exit(check(port))
    if sys.argv[1:]:
        sys.exit("usage: python live_demo.py [--check]")

    stopping = False

    def on_signal(signum, _frame):
        nonlocal stopping
        stopping = True
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    failures = 0
    while not stopping:
        proc = start_app(host, port, service_port)
        started = time.monotonic()
        due = next_reset(datetime.now(timezone.utc), reset_hour, reset_every)
        log(f"app started fresh (pid {proc.pid}) on {host}:{port}; next reset {due:%Y-%m-%d %H:%M:%S}Z")
        # Wall-clock, checked every second: if the host paused the container
        # past the reset time, the reset happens as soon as it wakes.
        while not stopping and proc.poll() is None and datetime.now(timezone.utc) < due:
            time.sleep(1)
        if stopping:
            stop_app(proc)
            break
        if proc.poll() is None:
            log("nightly reset: stopping the app")
            stop_app(proc)
            failures = 0
            continue
        log(f"the app exited on its own (exit {proc.returncode})")
        stop_app(proc)   # clears out anything it left behind
        failures = failures + 1 if time.monotonic() - started < 60 else 1
        delay = RESTART_BACKOFF[min(failures, len(RESTART_BACKOFF)) - 1]
        log(f"restarting it in {delay} s")
        for _ in range(delay):
            if stopping:
                break
            time.sleep(1)
    log("stopped")


if __name__ == "__main__":
    main()
