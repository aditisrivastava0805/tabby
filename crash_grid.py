"""Crash grid: crash the runner at every crash point on every payment, resume, check.

For each code under test (the real runner.py and service.py, then each planted bug,
a "mutant"), it runs one cell per crash point x payment of a 6-payment event:

  1. Start the service as a subprocess on a free port, with its own SQLite file.
  2. Run the runner with CRASH_AT=<point> CRASH_ON_STEP=<k>; it must exit 7.
  3. Run it again without CRASH_* (up to 3 times, since exit 3 is retryable) until exit 0.
  4. Read both SQLite files directly and check that every payment was recorded by the
     service exactly once, with the stored payload and key, and that every step is
     COMPLETED with the service's response saved.

Mutants are copies of runner.py / service.py in a temp directory with a small text
patch applied. The originals are never written to. Each patch must find its target
text exactly once, so a refactor of the core makes the harness fail loudly instead of
quietly testing unchanged code.

Run with:
  python crash_grid.py [--json] [--jobs N]

Exit code 0 when the real code passes every cell and every mutant is caught by at least
one cell; 1 otherwise. Standard library only, like the core.
"""

import argparse
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIXTURE = ROOT / "tests" / "fixtures" / "sushi_dinner.json"
CORE_FILES = ("runner.py", "service.py", "split.py")
POINTS = ("before_intent", "after_intent", "after_effect", "after_complete")
WINDOWS = {"before_intent": "A", "after_intent": "B", "after_effect": "C", "after_complete": "D"}
EXIT_CRASH = 7
MAX_RESUMES = 3
RUN_TIMEOUT = 30

# Failure codes, most serious first. A cell shows the first one it has.
FAILURES = {
    "EXIT": ("X", "the crashed run did not exit 7"),
    "DUP": ("D", "a payment was recorded more than once"),
    "MISSING": ("M", "a payment was never recorded"),
    "PAYLOAD": ("P", "a recorded request matches no stored payment"),
    "KEY": ("K", "a recorded request's key isn't the step's stored token"),
    "NOFINISH": ("N", f"no resume exited 0 in {MAX_RESUMES} tries"),
    "INCOMPLETE": ("I", "a step was left not COMPLETED"),
    "NORESP": ("R", "a COMPLETED step didn't save the service's response"),
}


class PatchError(Exception):
    pass


class Mutant:
    def __init__(self, key, title, file, patches, breaks):
        self.key = key
        self.title = title
        self.file = file
        self.patches = patches  # [(old, new)], each old must occur exactly once
        self.breaks = breaks  # the invariant from CLAUDE.md it breaks

    @property
    def label(self):
        return f"{self.key} {self.title}"


MUTANTS = [
    Mutant(
        "M1",
        "new token on retry",
        "runner.py",
        [(
            '            if status == "PENDING":\n'
            '                maybe_crash(crash, "before_intent", position)\n'
            "                token = start_step(conn, position)\n",
            '            if status == "PENDING":\n'
            '                maybe_crash(crash, "before_intent", position)\n'
            "            token = start_step(conn, position)  # MUTANT M1: new token even when IN_PROGRESS\n",
        )],
        "A retry reuses the stored token. Never generate a new token for an IN_PROGRESS step.",
    ),
    Mutant(
        "M2",
        "no dedup",
        "service.py",
        [(
            "    request_body = canonical(body)\n",
            "    dedup = False  # MUTANT M2: dedup off, as with --no-dedup\n"
            "    request_body = canonical(body)\n",
        )],
        "The service dedupes by idempotency token (idempotency_keys).",
    ),
    Mutant(
        "M3",
        "token saved after sending",
        "runner.py",
        [
            (
                "                token = start_step(conn, position)\n",
                "                token = str(uuid.uuid4())  # MUTANT M3: token in memory only\n",
            ),
            (
                '            maybe_crash(crash, "after_effect", position)\n',
                '            maybe_crash(crash, "after_effect", position)\n'
                '            if status == "PENDING":  # MUTANT M3: the intent write, moved after the request\n'
                "                conn.execute(\n"
                "                    \"UPDATE steps SET status = 'IN_PROGRESS', token = ? WHERE position = ?\",\n"
                "                    (token, position),\n"
                "                )\n",
            ),
        ],
        "The token is durably saved before the request is sent.",
    ),
    Mutant(
        "M4",
        "COMPLETED before the effect",
        "runner.py",
        [(
            "\"UPDATE steps SET status = 'IN_PROGRESS', token = ? WHERE position = ?\",\n",
            "\"UPDATE steps SET status = 'COMPLETED', token = ? WHERE position = ?\",  # MUTANT M4\n",
        )],
        "Step lifecycle: COMPLETED is set only after the service applied the effect and the"
        " response is saved (window D: COMPLETED means the effect happened).",
    ),
    Mutant(
        "M5",
        "dedup lookup removed, key insert kept",
        "service.py",
        [(
            "saved = None if not dedup else conn.execute(\n",
            "saved = None if True else conn.execute(  # MUTANT M5: lookup removed\n",
        )],
        "The service looks the token up in idempotency_keys before applying the effect.",
    ),
    Mutant(
        "M6",
        "started steps skipped on resume",
        "runner.py",
        [(
            '            if status == "COMPLETED":\n                continue\n',
            '            if status != "PENDING":  # MUTANT M6: IN_PROGRESS treated as done\n'
            "                continue\n",
        )],
        "Windows B and C: an IN_PROGRESS step is retried with its stored token.",
    ),
]


def apply_patch(text, old, new):
    """Replace old with new, insisting old occurs exactly once."""
    count = text.count(old)
    if count != 1:
        first = old.strip().splitlines()[0]
        raise PatchError(f"expected the patch target once, found it {count} times: {first!r}")
    return text.replace(old, new)


def build_mutant(mutant, dest):
    """Copy the core into dest and apply the mutant's patches to the copy."""
    dest.mkdir(parents=True, exist_ok=True)
    for name in CORE_FILES:
        shutil.copyfile(ROOT / name, dest / name)
    target = dest / mutant.file
    text = target.read_text()
    for old, new in mutant.patches:
        text = apply_patch(text, old, new)
    target.write_text(text)
    return dest


def load_fixture():
    data = json.loads(FIXTURE.read_text())
    payments = [(p["payer"], p["payee"], p["amount_cents"]) for p in data["expected"]["payments"]]
    # Payments are told apart by (payer, payee, amount); the checks rely on it.
    assert len(set(payments)) == len(payments)
    return data["input"], payments


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_service(code_dir, work):
    """Start service.py on a free port. Retries if another cell took the port first."""
    for _ in range(5):
        port = free_port()
        with open(work / "service.log", "a") as log:
            proc = subprocess.Popen(
                [sys.executable, str(code_dir / "service.py"),
                 "--db", str(work / "service.db"), "--port", str(port)],
                stdout=log, stderr=subprocess.STDOUT,
            )
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and proc.poll() is None:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                return proc, f"http://127.0.0.1:{port}"
            except OSError:
                time.sleep(0.02)
        proc.kill()
        proc.wait()
    raise RuntimeError("service did not start")


def run_runner(code_dir, work, url, crash=None):
    env = {k: v for k, v in os.environ.items() if k not in ("CRASH_AT", "CRASH_ON_STEP")}
    if crash:
        env["CRASH_AT"], env["CRASH_ON_STEP"] = crash[0], str(crash[1])
    result = subprocess.run(
        [sys.executable, str(code_dir / "runner.py"), "--db", str(work / "run.db"),
         "--event", str(work / "event.json"), "--service-url", url],
        capture_output=True, text=True, timeout=RUN_TIMEOUT, env=env,
    )
    with open(work / "runner.log", "a") as log:
        log.write(result.stdout + result.stderr)
    return result.returncode


def read_db(path, query):
    if not path.exists():
        return []
    conn = sqlite3.connect(path)
    try:
        return conn.execute(query).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def check(work, payments, crash_exit, resume_exits):
    """Return (failure codes in FAILURES order, detail lines)."""
    found, details = set(), []
    if crash_exit != EXIT_CRASH:
        found.add("EXIT")
        details.append(f"crashed run exited {crash_exit}")
    if resume_exits[-1] != 0:
        found.add("NOFINISH")
        details.append(f"resume exits {resume_exits}")

    steps = read_db(work / "run.db",
                    "SELECT position, payer, payee, amount_cents, status, token, response_body"
                    " FROM steps ORDER BY position")
    rows = read_db(work / "service.db",
                   "SELECT id, idempotency_key, payer, payee, amount_cents"
                   " FROM payment_requests ORDER BY id")
    stored = [(payer, payee, amount) for _, payer, payee, amount, *_ in steps]
    if stored and stored != payments:
        found.add("PAYLOAD")
        details.append("stored steps differ from the fixture's payments")

    for position, payment in enumerate(payments, start=1):
        matching = [r for r in rows if (r[2], r[3], r[4]) == payment]
        step = steps[position - 1] if position <= len(steps) else None
        if len(matching) > 1:
            found.add("DUP")
            details.append(f"payment {position}: {len(matching)} requests recorded")
        elif not matching:
            found.add("MISSING")
            details.append(f"payment {position}: no request recorded")
        if step is None or step[4] != "COMPLETED":
            found.add("INCOMPLETE")
            details.append(f"payment {position}: step {step[4] if step else 'absent'}")
            continue
        if len(matching) == 1:
            row = matching[0]
            if row[1] != step[5]:
                found.add("KEY")
                details.append(f"payment {position}: recorded key isn't the stored token")
            try:
                saved_id = json.loads(step[6] or "")["request_id"]
            except (ValueError, KeyError, TypeError):
                saved_id = None
            if saved_id != row[0]:
                found.add("NORESP")
                details.append(f"payment {position}: saved response {step[6]!r}")
    for r in rows:
        if (r[2], r[3], r[4]) not in payments:
            found.add("PAYLOAD")
            details.append(f"request {r[0]} matches no stored payment")
    return [code for code in FAILURES if code in found], details


def run_cell(code_dir, point, step, cells_root, event):
    work = Path(tempfile.mkdtemp(dir=cells_root, prefix=f"{point}-{step}-"))
    (work / "event.json").write_text(json.dumps(event))
    proc, url = start_service(code_dir, work)
    try:
        crash_exit = run_runner(code_dir, work, url, crash=(point, step))
        resume_exits = []
        for _ in range(MAX_RESUMES):
            resume_exits.append(run_runner(code_dir, work, url))
            if resume_exits[-1] == 0:
                break
    finally:
        proc.kill()
        proc.wait()
    return {"point": point, "step": step, "crash_exit": crash_exit,
            "resume_exits": resume_exits, "work": work}


def run_grid(keys=None, points=POINTS, steps=None, jobs=None):
    """Run the grid. keys: "real" and/or mutant keys (default all). Returns a dict."""
    event, payments = load_fixture()
    steps = steps or list(range(1, len(payments) + 1))
    codes = [("real", "real", None)] + [(m.key, m.label, m) for m in MUTANTS]
    if keys is not None:
        codes = [c for c in codes if c[0] in keys]
    jobs = jobs or min(8, os.cpu_count() or 1)

    with tempfile.TemporaryDirectory(prefix="crash-grid-") as tmp:
        tmp = Path(tmp)
        tasks = []
        for key, _, mutant in codes:
            code_dir = ROOT if mutant is None else build_mutant(mutant, tmp / key / "code")
            cells_root = tmp / key / "cells"
            cells_root.mkdir(parents=True)
            for point in points:
                for step in steps:
                    tasks.append((key, code_dir, point, step, cells_root))
        # Cells run side by side, each with its own service, files and port. Inside a
        # cell the runner is the real, strictly sequential one.
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = [pool.submit(run_cell, code_dir, point, step, cells_root, event)
                       for key, code_dir, point, step, cells_root in tasks]
            raw = [f.result() for f in futures]
        results = {}
        for (key, *_), cell in zip(tasks, raw):
            failures, details = check(cell.pop("work"), payments,
                                      cell["crash_exit"], cell["resume_exits"])
            cell.update(result=failures[0] if failures else "PASS",
                        failures=failures, details=details)
            results.setdefault(key, []).append(cell)

    report = {"fixture": str(FIXTURE.relative_to(ROOT)), "payments": len(payments),
              "points": list(points), "steps": steps, "codes": []}
    for key, label, mutant in codes:
        report["codes"].append({
            "key": key, "label": label,
            "file": mutant.file if mutant else None,
            "breaks": mutant.breaks if mutant else None,
            "cells": results[key],
        })
    return report


def summarize(code, points, steps):
    cells = code["cells"]
    if code["key"] == "real":
        passed = sum(c["result"] == "PASS" for c in cells)
        return f"real: guarantee held in {passed}/{len(cells)} cells"
    caught, missed = [], []
    for point in points:
        hits = [c for c in cells if c["point"] == point and c["result"] != "PASS"]
        if hits:
            kinds = sorted({c["result"] for c in hits}, key=list(FAILURES).index)
            caught.append(f"{point} on {len(hits)}/{len(steps)} payments ({', '.join(kinds)})")
        else:
            missed.append(point)
    text = f"{code['label']}: "
    text += "caught by " + ", ".join(caught) if caught else "NOT CAUGHT"
    if missed:
        text += "; missed by " + ", ".join(missed)
    return text


def render(report):
    points, steps = report["points"], report["steps"]
    name_width = max(len(c["label"]) for c in report["codes"]) + 2
    col_width = max(2 * len(steps) + 4, 17)
    lines = [
        f"Crash grid: {report['fixture']} ({report['payments']} payments)",
        "Each cell: crash at <point> on payment K, resume until exit 0, check both databases.",
        "",
        (" " * name_width + "".join(f"{WINDOWS[p]} {p}".ljust(col_width) for p in points)).rstrip(),
        (" " * name_width
         + "".join(" ".join(str(s) for s in steps).ljust(col_width) for _ in points)).rstrip(),
    ]
    for code in report["codes"]:
        by_cell = {(c["point"], c["step"]): c["result"] for c in code["cells"]}
        row = code["label"].ljust(name_width)
        for point in points:
            marks = [("." if by_cell[(point, s)] == "PASS" else FAILURES[by_cell[(point, s)]][0])
                     for s in steps]
            row += " ".join(marks).ljust(col_width)
        lines.append(row.rstrip())
    lines += ["", ". guarantee held"]
    lines += [f"{letter} {text}" for letter, text in FAILURES.values()]
    lines += [""] + [summarize(c, points, steps) for c in report["codes"]]
    return "\n".join(lines)


def ok(report):
    """The real code passes every cell and every mutant is caught at least once."""
    for code in report["codes"]:
        results = [c["result"] for c in code["cells"]]
        if code["key"] == "real" and any(r != "PASS" for r in results):
            return False
        if code["key"] != "real" and all(r == "PASS" for r in results):
            return False
    return True


def main():
    parser = argparse.ArgumentParser(description="Crash the runner everywhere; plant bugs; compare")
    parser.add_argument("--json", action="store_true", help="print the full results as JSON")
    parser.add_argument("--jobs", type=int, default=None,
                        help="cells to run side by side (default: CPU count, at most 8)")
    args = parser.parse_args()
    started = time.monotonic()
    report = run_grid(jobs=args.jobs)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(render(report))
        cells = sum(len(c["cells"]) for c in report["codes"])
        print(f"\n{cells} runs in {time.monotonic() - started:.0f} s")
    return 0 if ok(report) else 1


if __name__ == "__main__":
    sys.exit(main())
