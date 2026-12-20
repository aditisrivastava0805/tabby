"""P5: serve.py, the container entry point. Mode dispatch, settings, and the
nightly backup (folder contents, the atomic rename, rotation, and never
touching anything outside data/backups)."""

import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

import serve

ROOT = Path(__file__).resolve().parent.parent


def test_blank_mode_is_product():
    assert serve.mode_from_env({}) == "product"
    assert serve.mode_from_env({"TABBY_MODE": ""}) == "product"
    assert serve.mode_from_env({"TABBY_MODE": "  "}) == "product"


def test_named_modes():
    assert serve.mode_from_env({"TABBY_MODE": "product"}) == "product"
    assert serve.mode_from_env({"TABBY_MODE": "showcase"}) == "showcase"
    assert serve.mode_from_env({"TABBY_MODE": "Showcase"}) == "showcase"


def test_invalid_mode_lists_the_two_values():
    with pytest.raises(SystemExit) as error:
        serve.mode_from_env({"TABBY_MODE": "demo"})
    assert "product" in str(error.value) and "showcase" in str(error.value)


def test_invalid_mode_exits_nonzero_as_a_script():
    result = subprocess.run([sys.executable, str(ROOT / "serve.py")],
                            env={"TABBY_MODE": "nope", "PATH": ""}, capture_output=True, text=True)
    assert result.returncode != 0
    assert "product" in result.stderr and "showcase" in result.stderr


def test_settings_defaults_and_overrides():
    assert serve.settings({}) == ("0.0.0.0", 8000, 8001, 10, None, 7)
    got = serve.settings({"PORT": "8001", "HOST": "127.0.0.1", "BACKUP_HOUR_UTC": "3",
                          "BACKUP_EVERY_SECONDS": "20", "BACKUP_KEEP": "2"})
    assert got == ("127.0.0.1", 8001, 8002, 3, 20, 2)


@pytest.mark.parametrize("name,value", [("BACKUP_HOUR_UTC", "24"), ("BACKUP_KEEP", "0"),
                                        ("BACKUP_EVERY_SECONDS", "1"), ("PORT", "abc")])
def test_settings_reject_bad_numbers(name, value):
    with pytest.raises(SystemExit) as error:
        serve.settings({name: value})
    assert name in str(error.value)


# --- backups ----------------------------------------------------------------------

def make_db(path, rows):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (x)")
    conn.executemany("INSERT INTO t VALUES (?)", [(r,) for r in rows])
    conn.commit()
    conn.close()


def rows(path):
    conn = sqlite3.connect(path)
    try:
        return [r[0] for r in conn.execute("SELECT x FROM t ORDER BY x")]
    finally:
        conn.close()


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    (d / "runs").mkdir(parents=True)
    make_db(d / "app.db", [1, 2])
    make_db(d / "service.db", [3])
    make_db(d / "runs" / "settle-up-1.db", [4])
    (d / "runs" / "settle-up-1.json").write_text('{"event": 1}')
    (d / "runs" / "settle-up-1.log").write_text("log line\n")
    (d / "service.log").write_text("not backed up")
    return d


def at(second=0):
    return datetime(2026, 12, 20, 10, 0, second, tzinfo=timezone.utc)


def test_backup_folder_has_every_database_and_event_file(data):
    folder = serve.make_backup(data, at(), keep=7)
    assert folder == data / "backups" / "20261220T100000Z"
    assert rows(folder / "app.db") == [1, 2]
    assert rows(folder / "service.db") == [3]
    assert rows(folder / "runs" / "settle-up-1.db") == [4]
    assert (folder / "runs" / "settle-up-1.json").read_text() == '{"event": 1}'
    assert (folder / "runs" / "settle-up-1.log").read_text() == "log line\n"


def test_backup_is_renamed_into_place(data, monkeypatch):
    """While the copy runs the folder is a .tmp- one; if it is cut off, no
    folder with a backup name exists. A stale .tmp- folder is cleaned up."""
    seen = []
    real = serve.copy_sqlite

    def spy(source, target):
        seen.append(sorted(p.name for p in (data / "backups").iterdir()))
        real(source, target)
    monkeypatch.setattr(serve, "copy_sqlite", spy)
    serve.make_backup(data, at(), keep=7)
    assert seen[0] == [".tmp-20261220T100000Z"]
    assert [p.name for p in (data / "backups").iterdir()] == ["20261220T100000Z"]

    def cut_off(source, target):
        raise OSError("disk full")
    monkeypatch.setattr(serve, "copy_sqlite", cut_off)
    with pytest.raises(OSError):
        serve.make_backup(data, at(5), keep=7)
    names = sorted(p.name for p in (data / "backups").iterdir())
    assert "20261220T100005Z" not in names   # never looks complete
    monkeypatch.setattr(serve, "copy_sqlite", real)
    serve.make_backup(data, at(9), keep=7)
    assert not any(p.name.startswith(".tmp-") for p in (data / "backups").iterdir())


def test_rotation_keeps_the_newest_and_touches_nothing_else(data):
    (data / "backups" / "notes").mkdir(parents=True)
    (data / "backups" / "notes" / "keep.txt").write_text("mine")
    (data / "backups" / "readme.txt").write_text("mine too")
    for second in range(5):
        serve.make_backup(data, at(second), keep=3)
    names = sorted(p.name for p in (data / "backups").iterdir())
    assert names == ["20261220T100002Z", "20261220T100003Z", "20261220T100004Z",
                     "notes", "readme.txt"]
    assert (data / "backups" / "notes" / "keep.txt").read_text() == "mine"
    # outside backups/: untouched
    assert rows(data / "app.db") == [1, 2]
    assert (data / "service.log").read_text() == "not backed up"


def test_backup_with_no_runs_folder(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    make_db(d / "app.db", [1])
    folder = serve.make_backup(d, at(), keep=2)
    assert (folder / "app.db").exists() and not (folder / "service.db").exists()
    assert not (folder / "runs").exists()
