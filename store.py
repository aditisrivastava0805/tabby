"""The app's SQLite database (app.db): schema, seed data, reads and writes.

No money math here. Shares, balances and payments come from split.py; this
module only stores what people typed and turns it into split.py's event format.

Every table is STRICT: SQLite then refuses a float or a string in an INTEGER
column, so "money is integer cents" is enforced by the database too.
"""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS people (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE IF NOT EXISTS groups (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS memberships (
    group_id  INTEGER NOT NULL REFERENCES groups(id),
    person_id INTEGER NOT NULL REFERENCES people(id),
    PRIMARY KEY (group_id, person_id)
) STRICT;

CREATE TABLE IF NOT EXISTS outings (
    id         INTEGER PRIMARY KEY,
    group_id   INTEGER NOT NULL REFERENCES groups(id),
    title      TEXT NOT NULL,
    date       TEXT,
    created_at TEXT NOT NULL,
    client_key TEXT UNIQUE,
    client_body TEXT,   -- canonical JSON of the request that used client_key
    CHECK ((client_key IS NULL) = (client_body IS NULL))
) STRICT;

CREATE TABLE IF NOT EXISTS receipts (
    id                  INTEGER PRIMARY KEY,
    outing_id           INTEGER NOT NULL REFERENCES outings(id),
    position            INTEGER NOT NULL,
    label               TEXT NOT NULL,
    payer_id            INTEGER NOT NULL REFERENCES people(id),
    kind                TEXT NOT NULL CHECK (kind IN ('itemized', 'even')),
    tax_cents           INTEGER,
    tip_cents           INTEGER,
    total_cents         INTEGER,
    printed_total_cents INTEGER,
    CHECK ((kind = 'itemized' AND tax_cents IS NOT NULL AND tip_cents IS NOT NULL
                              AND total_cents IS NULL)
        OR (kind = 'even'     AND total_cents IS NOT NULL
                              AND tax_cents IS NULL AND tip_cents IS NULL))
) STRICT;

CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY,
    receipt_id  INTEGER NOT NULL REFERENCES receipts(id),
    position    INTEGER NOT NULL,
    name        TEXT NOT NULL,
    price_cents INTEGER NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS item_sharers (
    item_id   INTEGER NOT NULL REFERENCES items(id),
    person_id INTEGER NOT NULL REFERENCES people(id),
    PRIMARY KEY (item_id, person_id)
) STRICT;

CREATE TABLE IF NOT EXISTS even_sharers (
    receipt_id INTEGER NOT NULL REFERENCES receipts(id),
    person_id  INTEGER NOT NULL REFERENCES people(id),
    PRIMARY KEY (receipt_id, person_id)
) STRICT;

-- W3: one row per Approve. The event the runner gets is stored here, so a
-- Resume rewrites exactly the same file (the runner refuses a changed one).
CREATE TABLE IF NOT EXISTS settle_ups (
    id             INTEGER PRIMARY KEY,
    group_id       INTEGER NOT NULL REFERENCES groups(id),
    client_key     TEXT NOT NULL UNIQUE,   -- decision 51: one Approve, one settle-up
    client_body    TEXT NOT NULL,          -- canonical JSON of the request
    event_json     TEXT NOT NULL,
    run_db         TEXT NOT NULL,          -- relative to the data folder (decision 47)
    payment_count  INTEGER NOT NULL,
    crash_on_step  INTEGER,                -- --demo only (decision 55)
    created_at     TEXT NOT NULL,
    completed_at   TEXT,                   -- set once every payment is delivered
    last_exit_code INTEGER,
    seeded         INTEGER NOT NULL DEFAULT 0 CHECK (seeded IN (0, 1))
                   -- X1: --demo sample history, inserted directly, never sent
) STRICT;

-- At most one unfinished settle-up per group, enforced by the database, so
-- two simultaneous Approves can't both get through.
CREATE UNIQUE INDEX IF NOT EXISTS one_unfinished_settle_up_per_group
    ON settle_ups (group_id) WHERE completed_at IS NULL;

-- An outing is in at most one settle-up (outing_id is the key), and being
-- here is what locks it (decision 52).
CREATE TABLE IF NOT EXISTS settle_up_outings (
    outing_id    INTEGER PRIMARY KEY REFERENCES outings(id),
    settle_up_id INTEGER NOT NULL REFERENCES settle_ups(id)
) STRICT;

-- S-A (decision 106): a delivered payment request someone recorded as paid.
-- A payment is one runner step, so (settle-up, step position) names it. The
-- primary key allows one row per payment, so a repeated "mark paid" can never
-- add a second one. Unmarking deletes the row. IF NOT EXISTS: an older app.db
-- gains this table on the next start, without --reset.
CREATE TABLE IF NOT EXISTS payment_marks (
    settle_up_id INTEGER NOT NULL REFERENCES settle_ups(id),
    position     INTEGER NOT NULL CHECK (position >= 1),
    marked_by    INTEGER NOT NULL REFERENCES people(id),
    marked_at    TEXT NOT NULL,
    PRIMARY KEY (settle_up_id, position)
) STRICT;

-- S-C (decisions 127, 128): a named set of a group's members, offered as a
-- quick pick in add-outing step 4. Selection only: no money is stored. The
-- name is unique in its group, so saving the same set twice keeps one row.
CREATE TABLE IF NOT EXISTS saved_splits (
    id         INTEGER PRIMARY KEY,
    group_id   INTEGER NOT NULL REFERENCES groups(id),
    name       TEXT NOT NULL,
    created_by INTEGER NOT NULL REFERENCES people(id),
    created_at TEXT NOT NULL,
    UNIQUE (group_id, name)
) STRICT;

CREATE TABLE IF NOT EXISTS saved_split_members (
    saved_split_id INTEGER NOT NULL REFERENCES saved_splits(id),
    person_id      INTEGER NOT NULL REFERENCES people(id),
    PRIMARY KEY (saved_split_id, person_id)
) STRICT;

-- S-D (decisions 132-134): the group's activity feed. A row is written in the
-- same transaction as the change it describes, so the two commit together or
-- not at all, and only when something actually changed (a repeat adds none).
-- Facts are copied as they were at the time (the title then, the amount sent),
-- so a later rename doesn't rewrite history. The text is built in activity.py.
CREATE TABLE IF NOT EXISTS activity (
    id           INTEGER PRIMARY KEY,   -- feed order = commit order
    group_id     INTEGER NOT NULL REFERENCES groups(id),
    actor_id     INTEGER REFERENCES people(id),  -- NULL only for seeded settle-ups
    kind         TEXT NOT NULL CHECK (kind IN ('outing_added', 'outing_edited',
                  'outing_deleted', 'settled_up', 'marked_paid', 'unmarked_paid',
                  'member_added')),
    outing_id    INTEGER REFERENCES outings(id),
    settle_up_id INTEGER REFERENCES settle_ups(id),
    title        TEXT,      -- the outing's title at the time
    old_title    TEXT,      -- an edit that renamed: the title before
    amount_cents INTEGER,   -- marks: the request's amount, copied from the runner step
    count        INTEGER,   -- settle-ups: how many requests
    payer_id     INTEGER REFERENCES people(id),
    payee_id     INTEGER REFERENCES people(id),
    person_id    INTEGER REFERENCES people(id),  -- member_added: who joined
    seeded       INTEGER NOT NULL DEFAULT 0 CHECK (seeded IN (0, 1)),
    created_at   TEXT NOT NULL,
    CHECK (actor_id IS NOT NULL OR seeded = 1)
) STRICT;

-- X2 part 1: an invite link to a group, for accounts mode. Only a hash of the
-- link's random token is stored, so a copy of app.db holds no working link.
-- A link can be used by any number of people until it expires.
CREATE TABLE IF NOT EXISTS invites (
    id         INTEGER PRIMARY KEY,
    group_id   INTEGER NOT NULL REFERENCES groups(id),
    token_hash TEXT NOT NULL UNIQUE,   -- sha256 hex of the token
    created_by INTEGER NOT NULL REFERENCES people(id),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
) STRICT;

-- A log is never rewritten: the database refuses any change to a written entry.
CREATE TRIGGER IF NOT EXISTS activity_no_update BEFORE UPDATE ON activity
    BEGIN SELECT RAISE(ABORT, 'activity is append-only'); END;
CREATE TRIGGER IF NOT EXISTS activity_no_delete BEFORE DELETE ON activity
    BEGIN SELECT RAISE(ABORT, 'activity is append-only'); END;
"""

# Decision 52: a locked outing's rows can't change, whatever code path tries.
# For each table, the SQL that finds the outing a row belongs to ({r} is OLD
# or NEW). S-C's edit and delete go through these too: a locked outing can't
# be replaced or soft-deleted, whatever the app code checks first.
OUTING_OF_ROW = {
    "outings": "{r}.id",
    "receipts": "{r}.outing_id",
    "items": "(SELECT outing_id FROM receipts WHERE id = {r}.receipt_id)",
    "item_sharers": "(SELECT r.outing_id FROM items i JOIN receipts r ON r.id = i.receipt_id"
                    " WHERE i.id = {r}.item_id)",
    "even_sharers": "(SELECT outing_id FROM receipts WHERE id = {r}.receipt_id)",
}


def lock_triggers():
    sql = []
    for table, outing_of in OUTING_OF_ROW.items():
        rows = {"INSERT": ["NEW"], "UPDATE": ["OLD", "NEW"], "DELETE": ["OLD"]}
        for op, aliases in rows.items():
            if table == "outings" and op == "INSERT":
                continue  # a new outing can't be in a settle-up yet
            locked = " OR ".join(
                f"EXISTS (SELECT 1 FROM settle_up_outings WHERE outing_id = {outing_of.format(r=a)})"
                for a in aliases)
            sql.append(
                f"CREATE TRIGGER IF NOT EXISTS lock_{table}_{op.lower()}"
                f" BEFORE {op} ON {table} WHEN {locked}"
                f" BEGIN SELECT RAISE(ABORT, 'outing is locked'); END;")
    return "\n".join(sql)

# Decision 58: every name used in the hand-checked fixtures, and one group per
# fixture cast, each at most 10 people. No outings, so empty states show.
SEED_PEOPLE = [
    "Alex", "Blair", "Bob", "Cam", "Casey", "Drew",
    "Emery", "Finley", "Gray", "Harper", "Indy", "Jordan",
]
SEED_GROUPS = [
    ("Sushi crew", ["Alex", "Blair", "Casey", "Drew", "Emery", "Finley", "Gray"]),
    ("Weekend trip", ["Alex", "Harper", "Indy", "Jordan"]),
    ("Pizza night", ["Alex", "Bob", "Cam"]),
]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path):
    """One connection per request. Autocommit mode: transactions are explicit."""
    conn = sqlite3.connect(path, timeout=5, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def transaction(conn):
    """BEGIN IMMEDIATE takes the write lock up front, so a check-then-insert
    (such as "does this client_key exist yet?") can't interleave with another
    request doing the same. Everything inside commits together or not at all."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def init_db(path, reset=False, seed_people=True):
    """Create the database (and seed it) if it doesn't exist yet.
    seed_people=False (accounts mode, X2): a fresh database starts empty,
    since nobody can sign in as a seeded person."""
    path = Path(path)
    if reset and path.exists():
        path.unlink()
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = not path.exists()
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        conn.executescript(lock_triggers())
        add_missing_columns(conn)
        if fresh and seed_people:
            seed(conn)
    finally:
        conn.close()


def add_missing_columns(conn):
    """Columns added after an app.db may have been made (X1's settle_ups.seeded,
    S-C's outings.revision and outings.deleted_at), so an existing data folder
    keeps working without --reset."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(settle_ups)")}
    if "seeded" not in columns:
        conn.execute("ALTER TABLE settle_ups ADD COLUMN seeded INTEGER NOT NULL DEFAULT 0"
                     " CHECK (seeded IN (0, 1))")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(outings)")}
    if "revision" not in columns:
        # Decision 124: +1 on every edit, so a stale edit or Approve is noticed.
        conn.execute("ALTER TABLE outings ADD COLUMN revision INTEGER NOT NULL DEFAULT 1"
                     " CHECK (revision >= 1)")
    if "deleted_at" not in columns:
        # Decision 126: soft delete. The row stays, so its Save client_key
        # still names it and a late retry can't re-create the outing.
        conn.execute("ALTER TABLE outings ADD COLUMN deleted_at TEXT")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(people)")}
    if "firebase_uid" not in columns:
        # X2 part 1: the Firebase account a person belongs to; NULL for seeded
        # and Viewing-as people. SQLite can't add a UNIQUE column, so the
        # index below makes it unique (NULLs don't collide), old and new alike.
        conn.execute("ALTER TABLE people ADD COLUMN firebase_uid TEXT")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS people_firebase_uid"
                 " ON people (firebase_uid)")


def seed(conn):
    with transaction(conn):
        for name in SEED_PEOPLE:
            conn.execute("INSERT INTO people (name) VALUES (?)", (name,))
        for group_name, members in SEED_GROUPS:
            ids = [person_id(conn, name) for name in members]
            insert_group(conn, group_name, ids)


# --- people and groups -------------------------------------------------------

def person_id(conn, name):
    row = conn.execute("SELECT id FROM people WHERE name = ?", (name,)).fetchone()
    return row["id"] if row else None


def list_people(conn):
    rows = conn.execute("SELECT id, name FROM people ORDER BY name").fetchall()
    return [dict(row) for row in rows]


def existing_person_ids(conn, ids):
    marks = ",".join("?" * len(ids))
    rows = conn.execute(f"SELECT id FROM people WHERE id IN ({marks})", ids).fetchall()
    return {row["id"] for row in rows}


def person_for_uid(conn, uid):
    row = conn.execute("SELECT id, name FROM people WHERE firebase_uid = ?", (uid,)).fetchone()
    return dict(row) if row else None


def insert_account_person(conn, name, uid):
    """Call inside a transaction."""
    return conn.execute("INSERT INTO people (name, firebase_uid) VALUES (?, ?)",
                        (name, uid)).lastrowid


def visible_person_ids(conn, person_id):
    """Accounts mode: this person and everyone who shares a group with them."""
    rows = conn.execute(
        "SELECT DISTINCT o.person_id FROM memberships m"
        " JOIN memberships o ON o.group_id = m.group_id WHERE m.person_id = ?",
        (person_id,)).fetchall()
    return {row["person_id"] for row in rows} | {person_id}


def is_member(conn, group_id, person_id):
    return conn.execute("SELECT 1 FROM memberships WHERE group_id = ? AND person_id = ?",
                        (group_id, person_id)).fetchone() is not None


def insert_invite(conn, group_id, token_hash, created_by, expires_at):
    """Call inside a transaction."""
    conn.execute("INSERT INTO invites (group_id, token_hash, created_by, created_at, expires_at)"
                 " VALUES (?, ?, ?, ?, ?)", (group_id, token_hash, created_by, now(), expires_at))


def invite_for_hash(conn, token_hash):
    row = conn.execute("SELECT group_id, expires_at FROM invites WHERE token_hash = ?",
                       (token_hash,)).fetchone()
    return dict(row) if row else None


def insert_group(conn, name, member_ids):
    """Call inside a transaction."""
    group_id = conn.execute(
        "INSERT INTO groups (name, created_at) VALUES (?, ?)", (name, now())
    ).lastrowid
    add_members(conn, group_id, member_ids)
    return group_id


def add_members(conn, group_id, person_ids):
    """Returns the ids that weren't members yet (S-D: one feed entry each)."""
    added = []
    for pid in person_ids:
        cur = conn.execute(
            "INSERT OR IGNORE INTO memberships (group_id, person_id) VALUES (?, ?)",
            (group_id, pid))
        if cur.rowcount:
            added.append(pid)
    return added


def get_group(conn, group_id):
    row = conn.execute("SELECT id, name FROM groups WHERE id = ?", (group_id,)).fetchone()
    return dict(row) if row else None


def group_members(conn, group_id):
    rows = conn.execute(
        "SELECT p.id, p.name FROM memberships m JOIN people p ON p.id = m.person_id"
        " WHERE m.group_id = ? ORDER BY p.name",
        (group_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def list_groups(conn):
    rows = conn.execute(
        "SELECT g.id, g.name,"
        " (SELECT COUNT(*) FROM memberships m WHERE m.group_id = g.id) AS member_count,"
        " (SELECT COUNT(*) FROM outings o WHERE o.group_id = g.id AND o.deleted_at IS NULL)"
        " AS outing_count"
        " FROM groups g ORDER BY g.name, g.id"
    ).fetchall()
    return [dict(row) for row in rows]


def groups_for_person(conn, person_id):
    """The groups person_id belongs to, in the same order as list_groups."""
    return [g for g in list_groups(conn)
            if conn.execute("SELECT 1 FROM memberships WHERE group_id = ? AND person_id = ?",
                            (g["id"], person_id)).fetchone()]


def unsettled_outing_ids(conn, group_id):
    """The open outings: in no settle-up yet. Balances and the next settle-up
    cover exactly these (decisions 49, 50). An outing leaves this list when it
    is approved into a settle-up, not when sending finishes, so the hub's
    preview is always what the next Settle up would send."""
    rows = conn.execute(
        "SELECT id FROM outings WHERE group_id = ? AND deleted_at IS NULL"
        " AND id NOT IN (SELECT outing_id FROM settle_up_outings)"
        " ORDER BY date IS NULL, date, id",
        (group_id,),
    ).fetchall()
    return [row["id"] for row in rows]


def group_outing_ids(conn, group_id):
    rows = conn.execute(
        "SELECT id FROM outings WHERE group_id = ? AND deleted_at IS NULL"
        " ORDER BY date IS NULL, date, id",
        (group_id,),
    ).fetchall()
    return [row["id"] for row in rows]


# --- outings ------------------------------------------------------------------

def outing_for_key(conn, client_key):
    """(outing id, canonical body, deleted?) saved under client_key, or None."""
    row = conn.execute(
        "SELECT id, client_body, deleted_at FROM outings WHERE client_key = ?", (client_key,)
    ).fetchone()
    return (row["id"], row["client_body"], row["deleted_at"] is not None) if row else None


def insert_outing(conn, group_id, outing, client_key, client_body, created_at=None):
    """Write an outing and all its receipts, items and sharers.

    `outing` is the app's validated shape (person ids, not names). Call inside
    a transaction, so a half-written outing can never exist. created_at:
    fixed by the --demo sample history, otherwise now.
    """
    outing_id = conn.execute(
        "INSERT INTO outings (group_id, title, date, created_at, client_key, client_body)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (group_id, outing["title"], outing["date"], created_at or now(), client_key,
         client_body),
    ).lastrowid
    insert_receipts(conn, outing_id, outing["receipts"])
    return outing_id


def insert_receipts(conn, outing_id, receipts):
    for position, receipt in enumerate(receipts):
        itemized = receipt["kind"] == "itemized"
        receipt_id = conn.execute(
            "INSERT INTO receipts (outing_id, position, label, payer_id, kind,"
            " tax_cents, tip_cents, total_cents, printed_total_cents)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                outing_id, position, receipt["label"], receipt["payer_id"], receipt["kind"],
                receipt["tax_cents"] if itemized else None,
                receipt["tip_cents"] if itemized else None,
                None if itemized else receipt["total_cents"],
                receipt["printed_total_cents"],
            ),
        ).lastrowid
        if not itemized:
            conn.executemany(
                "INSERT INTO even_sharers (receipt_id, person_id) VALUES (?, ?)",
                [(receipt_id, pid) for pid in receipt["split_evenly_among"]],
            )
            continue
        for item_position, item in enumerate(receipt["items"]):
            item_id = conn.execute(
                "INSERT INTO items (receipt_id, position, name, price_cents) VALUES (?, ?, ?, ?)",
                (receipt_id, item_position, item["name"], item["price_cents"]),
            ).lastrowid
            conn.executemany(
                "INSERT INTO item_sharers (item_id, person_id) VALUES (?, ?)",
                [(item_id, pid) for pid in item["shared_by"]],
            )


def replace_outing(conn, outing_id, outing):
    """S-C (decision 123): an edit. Same id, group and Save client_key; title,
    date and every receipt replaced, revision + 1. Call inside a transaction.
    The lock triggers abort this for an outing in a settle-up."""
    receipts = "SELECT id FROM receipts WHERE outing_id = ?"
    items = f"SELECT id FROM items WHERE receipt_id IN ({receipts})"
    conn.execute(f"DELETE FROM item_sharers WHERE item_id IN ({items})", (outing_id,))
    conn.execute(f"DELETE FROM items WHERE receipt_id IN ({receipts})", (outing_id,))
    conn.execute(f"DELETE FROM even_sharers WHERE receipt_id IN ({receipts})", (outing_id,))
    conn.execute("DELETE FROM receipts WHERE outing_id = ?", (outing_id,))
    conn.execute("UPDATE outings SET title = ?, date = ?, revision = revision + 1 WHERE id = ?",
                 (outing["title"], outing["date"], outing_id))
    insert_receipts(conn, outing_id, outing["receipts"])


def delete_outing(conn, outing_id):
    """S-C (decision 126): soft delete. Call inside a transaction. Idempotent:
    the first deletion time stays. The lock trigger aborts it for an outing in
    a settle-up. Returns whether this call deleted it."""
    cur = conn.execute("UPDATE outings SET deleted_at = ? WHERE id = ? AND deleted_at IS NULL",
                       (now(), outing_id))
    return cur.rowcount > 0


def outing_row(conn, outing_id):
    """The outings row itself, deleted or not, or None."""
    row = conn.execute("SELECT * FROM outings WHERE id = ?", (outing_id,)).fetchone()
    return dict(row) if row else None


def load_outing(conn, outing_id):
    """An outing as stored, in the app's shape (person ids), or None (also
    for a deleted one)."""
    row = conn.execute(
        "SELECT id, group_id, title, date, created_at, revision FROM outings"
        " WHERE id = ? AND deleted_at IS NULL", (outing_id,)
    ).fetchone()
    if row is None:
        return None
    outing = dict(row)
    outing["receipts"] = []
    for r in conn.execute(
        "SELECT * FROM receipts WHERE outing_id = ? ORDER BY position", (outing_id,)
    ).fetchall():
        receipt = {"id": r["id"], "label": r["label"], "payer_id": r["payer_id"],
                   "kind": r["kind"], "printed_total_cents": r["printed_total_cents"]}
        if r["kind"] == "even":
            receipt["total_cents"] = r["total_cents"]
            receipt["split_evenly_among"] = sharer_ids(
                conn, "SELECT person_id FROM even_sharers WHERE receipt_id = ?", r["id"])
        else:
            receipt["tax_cents"] = r["tax_cents"]
            receipt["tip_cents"] = r["tip_cents"]
            receipt["items"] = [
                {"name": i["name"], "price_cents": i["price_cents"],
                 "shared_by": sharer_ids(
                     conn, "SELECT person_id FROM item_sharers WHERE item_id = ?", i["id"])}
                for i in conn.execute(
                    "SELECT id, name, price_cents FROM items WHERE receipt_id = ? ORDER BY position",
                    (r["id"],),
                ).fetchall()
            ]
        outing["receipts"].append(receipt)
    return outing


def sharer_ids(conn, sql, key):
    return sorted(row["person_id"] for row in conn.execute(sql, (key,)).fetchall())


# --- outing -> split.py event ---------------------------------------------------

def outing_event(outing, names, receipt_ids):
    """Build split.py's event format from an outing in the app's shape.

    names: person id -> name. receipt_ids: one event receipt id per receipt.
    Saved outings use "o<outing_id>/r<receipt_id>", so W3's combined settle-up
    event (decision 50) can concatenate outings without id collisions.
    The label, date and printed total stay in the app; split.py rejects
    unknown keys.
    """
    def people(ids):
        return sorted(names[pid] for pid in ids)

    receipts = []
    for receipt, rid in zip(outing["receipts"], receipt_ids):
        entry = {"id": rid, "payer": names[receipt["payer_id"]]}
        if receipt["kind"] == "even":
            entry["total_cents"] = receipt["total_cents"]
            entry["split_evenly_among"] = people(receipt["split_evenly_among"])
        else:
            entry["items"] = [
                {"name": item["name"], "price_cents": item["price_cents"],
                 "shared_by": people(item["shared_by"])}
                for item in receipt["items"]
            ]
            entry["tax_cents"] = receipt["tax_cents"]
            entry["tip_cents"] = receipt["tip_cents"]
        receipts.append(entry)
    return {"description": outing["title"], "receipts": receipts}


# --- settle-ups (W3) ------------------------------------------------------------

def get_settle_up(conn, settle_up_id):
    row = conn.execute("SELECT * FROM settle_ups WHERE id = ?", (settle_up_id,)).fetchone()
    return dict(row) if row else None


def settle_up_for_key(conn, client_key):
    row = conn.execute("SELECT * FROM settle_ups WHERE client_key = ?", (client_key,)).fetchone()
    return dict(row) if row else None


def unfinished_settle_up(conn, group_id):
    row = conn.execute(
        "SELECT * FROM settle_ups WHERE group_id = ? AND completed_at IS NULL", (group_id,)
    ).fetchone()
    return dict(row) if row else None


def group_settle_ups(conn, group_id):
    """Newest first."""
    rows = conn.execute(
        "SELECT * FROM settle_ups WHERE group_id = ? ORDER BY id DESC", (group_id,)
    ).fetchall()
    return [dict(row) for row in rows]


def settle_up_outing_ids(conn, settle_up_id):
    rows = conn.execute(
        "SELECT so.outing_id FROM settle_up_outings so JOIN outings o ON o.id = so.outing_id"
        " WHERE so.settle_up_id = ? ORDER BY o.date IS NULL, o.date, o.id",
        (settle_up_id,),
    ).fetchall()
    return [row["outing_id"] for row in rows]


def settle_up_of_outing(conn, outing_id):
    row = conn.execute(
        "SELECT s.* FROM settle_up_outings so JOIN settle_ups s ON s.id = so.settle_up_id"
        " WHERE so.outing_id = ?",
        (outing_id,),
    ).fetchone()
    return dict(row) if row else None


def insert_settle_up(conn, group_id, outing_ids, client_key, client_body, event_json,
                     payment_count, crash_on_step, created_at=None, seeded=False):
    """Create a settle-up and lock its outings. Call inside a transaction.

    The id is chosen here (under the write lock) because the run database's
    file name, stored in the same row, contains it. seeded (X1): --demo sample
    history; its run database is never created.
    """
    settle_up_id = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM settle_ups").fetchone()[0]
    conn.execute(
        "INSERT INTO settle_ups (id, group_id, client_key, client_body, event_json, run_db,"
        " payment_count, crash_on_step, created_at, seeded)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (settle_up_id, group_id, client_key, client_body, event_json,
         f"runs/settle-up-{settle_up_id}.db", payment_count, crash_on_step,
         created_at or now(), int(seeded)),
    )
    conn.executemany(
        "INSERT INTO settle_up_outings (outing_id, settle_up_id) VALUES (?, ?)",
        [(oid, settle_up_id) for oid in outing_ids],
    )
    return settle_up_id


def record_exit(conn, settle_up_id, exit_code):
    """The runner finished with exit_code. Exit 0 means every payment was delivered."""
    with transaction(conn):
        conn.execute("UPDATE settle_ups SET last_exit_code = ? WHERE id = ?",
                     (exit_code, settle_up_id))
        if exit_code == 0:
            mark_completed(conn, settle_up_id)


def payment_marks(conn, settle_up_id):
    """{position: {"by": person id, "at": time}} for a settle-up's paid payments."""
    rows = conn.execute(
        "SELECT position, marked_by, marked_at FROM payment_marks WHERE settle_up_id = ?",
        (settle_up_id,),
    ).fetchall()
    return {row["position"]: {"by": row["marked_by"], "at": row["marked_at"]} for row in rows}


def mark_paid(conn, settle_up_id, position, person_id):
    """Call inside a transaction. Idempotent: if it's already marked, the first
    marker and time stay (decision 107). Returns whether this call marked it."""
    cur = conn.execute(
        "INSERT INTO payment_marks (settle_up_id, position, marked_by, marked_at)"
        " VALUES (?, ?, ?, ?) ON CONFLICT (settle_up_id, position) DO NOTHING",
        (settle_up_id, position, person_id, now()),
    )
    return cur.rowcount > 0


def unmark_paid(conn, settle_up_id, position):
    """Call inside a transaction. Idempotent: unmarking an unmarked payment does
    nothing. Returns whether this call unmarked it."""
    cur = conn.execute("DELETE FROM payment_marks WHERE settle_up_id = ? AND position = ?",
                       (settle_up_id, position))
    return cur.rowcount > 0


def mark_completed(conn, settle_up_id):
    """Call inside a transaction. Idempotent: the first completion time stays."""
    conn.execute("UPDATE settle_ups SET completed_at = ? WHERE id = ? AND completed_at IS NULL",
                 (now(), settle_up_id))


# --- saved splits (S-C) ---------------------------------------------------------

def saved_splits(conn, group_id):
    """A group's saved people sets, by name: [{id, name, person_ids}]."""
    rows = conn.execute("SELECT id, name FROM saved_splits WHERE group_id = ? ORDER BY name, id",
                        (group_id,)).fetchall()
    return [{"id": r["id"], "name": r["name"],
             "person_ids": sharer_ids(
                 conn, "SELECT person_id FROM saved_split_members WHERE saved_split_id = ?",
                 r["id"])}
            for r in rows]


def saved_split(conn, saved_split_id):
    row = conn.execute("SELECT * FROM saved_splits WHERE id = ?", (saved_split_id,)).fetchone()
    return dict(row) if row else None


def saved_split_named(conn, group_id, name):
    """{id, name, person_ids} or None."""
    return next((s for s in saved_splits(conn, group_id) if s["name"] == name), None)


def insert_saved_split(conn, group_id, name, person_ids, created_by):
    """Call inside a transaction."""
    saved_split_id = conn.execute(
        "INSERT INTO saved_splits (group_id, name, created_by, created_at) VALUES (?, ?, ?, ?)",
        (group_id, name, created_by, now()),
    ).lastrowid
    conn.executemany(
        "INSERT INTO saved_split_members (saved_split_id, person_id) VALUES (?, ?)",
        [(saved_split_id, pid) for pid in person_ids],
    )
    return saved_split_id


def delete_saved_split(conn, saved_split_id):
    """Call inside a transaction. Idempotent."""
    conn.execute("DELETE FROM saved_split_members WHERE saved_split_id = ?", (saved_split_id,))
    conn.execute("DELETE FROM saved_splits WHERE id = ?", (saved_split_id,))


# --- activity feed (S-D) ---------------------------------------------------------

ACTIVITY_FACTS = ("outing_id", "settle_up_id", "title", "old_title", "amount_cents",
                  "count", "payer_id", "payee_id", "person_id")


def add_activity(conn, group_id, actor_id, kind, *, seeded=False, created_at=None, **facts):
    """One feed entry (decision 132). Call inside the transaction that made the
    change, and only when something changed (decision 134)."""
    unknown = set(facts) - set(ACTIVITY_FACTS)
    if unknown:
        raise ValueError(f"unknown activity facts: {sorted(unknown)}")
    columns = ["group_id", "actor_id", "kind", "seeded", "created_at", *facts]
    values = [group_id, actor_id, kind, int(seeded), created_at or now(), *facts.values()]
    conn.execute(f"INSERT INTO activity ({', '.join(columns)})"
                 f" VALUES ({', '.join('?' * len(columns))})", values)


def group_activity(conn, group_id):
    """The group's feed, newest first (by id: the order the changes committed)."""
    rows = conn.execute("SELECT * FROM activity WHERE group_id = ? ORDER BY id DESC",
                        (group_id,))
    return [dict(row) for row in rows]
