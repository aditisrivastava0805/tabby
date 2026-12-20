"""The container's entry point (P5): one image, two runtime modes.

    python serve.py           # what the container runs
    python serve.py --check   # health check: exit 0 if the app answers

TABBY_MODE picks the mode (decision 177):

  product (the default)  app.py --product: real accounts, your data kept on a
                         volume, a cold backup every night, unfinished
                         settle-ups finished automatically at every start.
  showcase               live_demo.py, unchanged: the public crash-safety
                         demo that resets itself every night.

Anything else is refused with a message, so a typo never quietly starts the
wrong mode.

The product supervisor reuses live_demo.py's helpers (own process group,
clean stop, reaping, restart back-off). It never starts a new app until the
old app's whole process group is gone, so a runner left over from the old app
can't race the auto-resume that the new app does at start (this is how the
hard-killed-app limitation in docs/limitations.md is avoided).

Nightly backup, cold (decision 182): at BACKUP_HOUR_UTC the app is stopped
cleanly, app.db, service.db and every run database are copied while nothing
is writing, then the app starts again. About 10 seconds of downtime. A
settle-up that was sending is finished by auto-resume at the restart.

Environment (product mode):
  PORT, HOST            as in live_demo.py (default 8000, 0.0.0.0)
  BACKUP_HOUR_UTC       hour of the nightly backup, 0-23, UTC (default 10)
  BACKUP_EVERY_SECONDS  back up every N seconds instead (testing)
  BACKUP_KEEP           how many backups to keep (default 7)
  FIREBASE_PROJECT_ID, FIREBASE_API_KEY, FIREBASE_AUTH_DOMAIN   (required)
"""

import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import live_demo

ROOT = Path(__file__).resolve().parent
MODES = ("product", "showcase")
STAMP = re.compile(r"^\d{8}T\d{6}Z$")   # 20261220T100000Z


def mode_from_env(env):
    """'product' (blank or unset) or 'showcase'; anything else exits with a message."""
    raw = (env.get("TABBY_MODE") or "").strip().lower()
    if raw in ("", "product"):
        return "product"
    if raw == "showcase":
        return "showcase"
    sys.exit(f"TABBY_MODE must be one of: {', '.join(MODES)} (or unset, which means product);"
             f" got {env.get('TABBY_MODE')!r}")


def settings(env):
    """(host, port, service_port, backup_hour, backup_every, backup_keep)."""
    def number(name, default, low, high):
        raw = env.get(name, "").strip()
        if not raw:
            return default
        if not raw.isdigit() or not low <= int(raw) <= high:
            sys.exit(f"{name} must be a whole number from {low} to {high}, not {raw!r}")
        return int(raw)
    port = number("PORT", 8000, 1, 65535)
    hour = number("BACKUP_HOUR_UTC", 10, 0, 23)
    every = number("BACKUP_EVERY_SECONDS", None, 5, 7 * 24 * 3600)
    keep = number("BACKUP_KEEP", 7, 1, 365)
    service_port = 8001 if port != 8001 else 8002   # internal, 127.0.0.1 only
    return env.get("HOST", "0.0.0.0"), port, service_port, hour, every, keep


def log(message):
    print(f"[serve {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z] {message}", flush=True)


# --- the backup -----------------------------------------------------------------------

def copy_sqlite(source, target):
    """Copy a SQLite file with SQLite's own backup API, not a byte copy, so a
    leftover journal from a killed writer is taken into account."""
    src = sqlite3.connect(source)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def make_backup(data_dir, now, keep):
    """Copy app.db, service.db and runs/ into data_dir/backups/<UTC stamp>/.
    Written into a temporary folder first and renamed into place, so a backup
    that was cut off never looks complete. Then rotate. Returns the folder."""
    data_dir = Path(data_dir)
    backups = data_dir / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    final, tmp = backups / stamp, backups / f".tmp-{stamp}"
    if final.exists():
        return final
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir()
    for name in ("app.db", "service.db"):
        if (data_dir / name).is_file():
            copy_sqlite(data_dir / name, tmp / name)
    runs = data_dir / "runs"
    if runs.is_dir():
        (tmp / "runs").mkdir()
        for path in sorted(runs.iterdir()):
            if not path.is_file():
                continue
            if path.suffix == ".db":
                copy_sqlite(path, tmp / "runs" / path.name)
            else:
                shutil.copy2(path, tmp / "runs" / path.name)
    os.rename(tmp, final)
    rotate(backups, keep)
    return final


def rotate(backups, keep):
    """Keep the newest `keep` backup folders. Only folders named like a backup
    (and leftover .tmp- folders) inside `backups` are ever removed."""
    backups = Path(backups)
    done = sorted(p for p in backups.iterdir() if p.is_dir() and STAMP.match(p.name))
    for old in done[:-keep] if keep else done:
        shutil.rmtree(old)
    for leftover in backups.glob(".tmp-*"):
        if leftover.is_dir():
            shutil.rmtree(leftover)


# --- the product supervisor -----------------------------------------------------------

def start_app(host, port, service_port):
    args = [sys.executable, str(ROOT / "app.py"), "--product", "--host", host,
            "--port", str(port), "--service-port", str(service_port)]
    # Its own session: the app leads a process group that holds its service and
    # every runner, so stop_app can wait until all of them are gone.
    return subprocess.Popen(args, cwd=ROOT, start_new_session=True)


def product_main():
    host, port, service_port, hour, every, keep = settings(os.environ)
    if sys.argv[1:] == ["--check"]:
        sys.exit(live_demo.check(port))
    if sys.argv[1:]:
        sys.exit("usage: python serve.py [--check]")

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
        due = live_demo.next_reset(datetime.now(timezone.utc), hour, every)
        log(f"product app started (pid {proc.pid}) on {host}:{port}; next backup {due:%Y-%m-%d %H:%M:%S}Z")
        while not stopping and proc.poll() is None and datetime.now(timezone.utc) < due:
            time.sleep(1)
        if stopping:
            live_demo.stop_app(proc)
            break
        if proc.poll() is None:
            log("nightly backup: stopping the app")
            live_demo.stop_app(proc)
            try:
                folder = make_backup(ROOT / "data", datetime.now(timezone.utc), keep)
                log(f"backup written: {folder.name}")
            except Exception as error:   # a failed backup must not keep the app down
                log(f"the backup failed: {error!r}")
            failures = 0
            continue
        log(f"the app exited on its own (exit {proc.returncode})")
        live_demo.stop_app(proc)
        if proc.returncode == 2:   # argparse's code: a settings mistake; restarting can't fix it
            sys.exit("the app refused its settings (see its message above); not restarting")
        failures = failures + 1 if time.monotonic() - started < 60 else 1
        delay = live_demo.RESTART_BACKOFF[min(failures, len(live_demo.RESTART_BACKOFF)) - 1]
        log(f"restarting it in {delay} s")
        for _ in range(delay):
            if stopping:
                break
            time.sleep(1)
    log("stopped")


def main():
    if mode_from_env(os.environ) == "showcase":
        live_demo.main()
    else:
        product_main()


if __name__ == "__main__":
    main()
