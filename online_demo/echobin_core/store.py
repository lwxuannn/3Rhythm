"""
The 3Rhythm SQLite database: one file (echobin.db) shared by the laptop host, the simulator
and the dashboard.

Connection rules (the same for every program):
    * WAL journal + 10 s busy timeout, so the host can write while the dashboard reads
    * every write is one transaction (`with conn:`)
    * the schema version is kept in PRAGMA user_version and upgraded in place

Migrations only ADD tables, columns and indexes; nothing is renamed or deleted, so an
older echobin.db keeps every row and older code can still read it. Before upgrading a file
that already holds data, a full copy is written next to it (echobin.db.backup-v1-<time>.db).

Schema (version 2)
    detections     one row per dropped item: model guess, confidence, all class scores,
                   bin sent to, sorting status, review status and the true label
                   (true_label is the administrator's answer; `predicted` is never changed)
    bin_levels     fullness readings (LEVEL) and the ESP32's FULL sensor records
    import_state   bookkeeping for the CSV import
    events         audit trail: what happened to a detection, and service errors
    review_log     every review change (old label -> new label), kept for traceability
    alerts         bin-full alert lifecycle: new -> acknowledged -> in_progress -> resolved
    notifications  outbox and delivery log of every alert message (pending, sent, failed...)
    bin_state      latest and previous level per bin, and whether its alert is armed
    collections    bin emptying records
    heartbeats     last news from every component, for the System page
"""
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

SCHEMA_VERSION = 2

BASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS detections(
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    predicted   TEXT NOT NULL,      -- the model's top guess (never changed by a review)
    confidence  REAL NOT NULL,      -- 0..1, the model's score for its top guess
    sent_to_bin TEXT NOT NULL,      -- bin the item was sent to (reject if unsure)
    true_label  TEXT,               -- the administrator's answer (NULL = not reviewed)
    reviewed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_detections_ts ON detections(ts);

CREATE TABLE IF NOT EXISTS bin_levels(
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    kind        TEXT NOT NULL,      -- LEVEL or FULL
    bin         TEXT NOT NULL,
    percent     INTEGER NOT NULL,
    distance_mm INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_levels_bin_ts ON bin_levels(bin, ts);

CREATE TABLE IF NOT EXISTS import_state(
    source        TEXT PRIMARY KEY,
    rows_imported INTEGER NOT NULL,
    fingerprint   TEXT NOT NULL
);
"""

# Version 2: new columns on the old tables (added one by one, only if missing) ...
V2_COLUMNS = {
    "detections": [
        ("uid", "TEXT"),                       # detection id used in logs, events, Telegram
        ("source", "TEXT"),                    # hardware | simulator | import
        ("probs", "TEXT"),                     # JSON {class: score} when the model gave them
        ("audio_ref", "TEXT"),                 # saved clip or simulator sample, if any
        ("needs_review", "INTEGER NOT NULL DEFAULT 0"),   # confidence below review level
        ("review_status", "TEXT"),             # confirmed | corrected | ambiguous | NULL
        ("review_note", "TEXT"),
        ("sort_status", "TEXT"),               # see services.SORT_STATUSES
    ],
    "bin_levels": [("uid", "TEXT"), ("source", "TEXT")],
}

# ... and new tables.
V2_SCHEMA = """
CREATE UNIQUE INDEX IF NOT EXISTS uq_detections_uid ON detections(uid) WHERE uid IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_detections_review ON detections(review_status, needs_review);
CREATE UNIQUE INDEX IF NOT EXISTS uq_levels_uid ON bin_levels(uid) WHERE uid IS NOT NULL;

CREATE TABLE IF NOT EXISTS events(
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    detection_uid TEXT,               -- NULL for events that belong to no detection
    kind          TEXT NOT NULL,      -- see services.EVENT_KINDS, or "error"
    detail        TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT ''   -- component that reported it
);
CREATE INDEX IF NOT EXISTS idx_events_uid ON events(detection_uid);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);

CREATE TABLE IF NOT EXISTS review_log(
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    detection_id INTEGER NOT NULL,
    old_label    TEXT,
    new_label    TEXT,
    status       TEXT,                -- confirmed | corrected | ambiguous | cleared
    note         TEXT NOT NULL DEFAULT '',
    by_user      TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_review_log_det ON review_log(detection_id);

CREATE TABLE IF NOT EXISTS alerts(
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    bin              TEXT NOT NULL,
    status           TEXT NOT NULL,   -- new | acknowledged | in_progress | resolved
    severity         TEXT NOT NULL,   -- HIGH | CRITICAL
    opened_ts        TEXT NOT NULL,
    opened_epoch     REAL NOT NULL,
    opened_percent   INTEGER NOT NULL,
    peak_percent     INTEGER NOT NULL,
    last_percent     INTEGER NOT NULL,
    acknowledged_ts  TEXT,
    acknowledged_by  TEXT,
    started_ts       TEXT,            -- emptying in progress since
    worker           TEXT,            -- who is emptying it
    resolved_ts      TEXT,
    resolved_by      TEXT,            -- "sensor" when the level dropped, else a name
    resolved_percent INTEGER,
    reminders        INTEGER NOT NULL DEFAULT 0,
    last_notified_epoch REAL NOT NULL,
    pause_until_epoch   REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_alerts_bin_status ON alerts(bin, status);

CREATE TABLE IF NOT EXISTS notifications(
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    epoch        REAL NOT NULL,
    alert_id     INTEGER,
    kind         TEXT NOT NULL,       -- FULL | REMINDER | ESCALATED | ACK | EMPTIED | RESOLVED | REPORT
    bin          TEXT NOT NULL DEFAULT '',
    percent      INTEGER,
    severity     TEXT NOT NULL DEFAULT '',
    by_user      TEXT NOT NULL DEFAULT '',
    channel      TEXT NOT NULL DEFAULT 'telegram',
    status       TEXT NOT NULL,       -- pending | sent | failed | not_configured | expired
    attempts     INTEGER NOT NULL DEFAULT 0,
    error        TEXT NOT NULL DEFAULT '',
    delivered_ts TEXT,
    message_id   INTEGER,
    body         TEXT NOT NULL DEFAULT ''   -- extra text (reports)
);
CREATE INDEX IF NOT EXISTS idx_notifications_status ON notifications(status, epoch);

CREATE TABLE IF NOT EXISTS bin_state(
    bin             TEXT PRIMARY KEY,
    percent         INTEGER NOT NULL,
    ts              TEXT NOT NULL,
    epoch           REAL NOT NULL,
    prev_percent    INTEGER,
    prev_ts         TEXT,
    armed           INTEGER NOT NULL DEFAULT 1,   -- a new alert may open
    last_emptied_ts TEXT
);

CREATE TABLE IF NOT EXISTS collections(
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    bin            TEXT NOT NULL,
    alert_id       INTEGER,
    started_ts     TEXT,
    completed_ts   TEXT NOT NULL,
    worker         TEXT NOT NULL DEFAULT '',
    percent_before INTEGER,
    percent_after  INTEGER,
    method         TEXT NOT NULL      -- sensor | manual
);
CREATE INDEX IF NOT EXISTS idx_collections_bin ON collections(bin, completed_ts);

CREATE TABLE IF NOT EXISTS heartbeats(
    component        TEXT PRIMARY KEY,
    state            TEXT NOT NULL,   -- ok | error | info
    detail           TEXT NOT NULL DEFAULT '',
    error            TEXT NOT NULL DEFAULT '',
    last_seen_epoch  REAL NOT NULL,
    last_ok_epoch    REAL,
    last_error_epoch REAL,
    updated_ts       TEXT NOT NULL
);
"""

_migrate_lock = threading.Lock()


def now_ts(clock=time.time):
    return datetime.fromtimestamp(clock()).strftime("%Y-%m-%d %H:%M:%S")


def _columns(conn, table):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _statements(script):
    return [s.strip() for s in script.split(";") if s.strip()]


def backup(path, label="manual"):
    """Copy the database (consistent even while others write). Returns the copy's path."""
    path = Path(path)
    out = path.with_name(f"{path.name}.backup-{label}-{time.strftime('%Y%m%d_%H%M%S')}.db")
    src = sqlite3.connect(path, timeout=10)
    dst = sqlite3.connect(out)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return out


def _has_data(conn):
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return any(conn.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone()
               for t in ("detections", "bin_levels") if t in tables)


def migrate(conn, path=None):
    """Bring the database up to SCHEMA_VERSION. Safe to call on every start, and from two
    programs at once (the second one waits, then finds nothing left to do)."""
    if conn.execute("PRAGMA user_version").fetchone()[0] >= SCHEMA_VERSION:
        return False
    with _migrate_lock:
        if path is not None and _has_data(conn):
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            copy = backup(path, f"v{max(version, 1)}")
            print(f"[db] Upgrading {Path(path).name} to schema {SCHEMA_VERSION}; "
                  f"backup written to {copy.name}")
        conn.execute("BEGIN IMMEDIATE")             # one writer at a time, across programs
        try:
            if conn.execute("PRAGMA user_version").fetchone()[0] >= SCHEMA_VERSION:
                conn.rollback()
                return False
            for sql in _statements(BASE_SCHEMA):
                conn.execute(sql)
            for table, cols in V2_COLUMNS.items():
                have = _columns(conn, table)
                for name, kind in cols:
                    if name not in have:
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
            for sql in _statements(V2_SCHEMA):
                conn.execute(sql)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return True


def connect(path, check_same_thread=True):
    """Open (and if needed create or upgrade) the database at `path`."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, check_same_thread=check_same_thread,
                           isolation_level="DEFERRED")
    conn.execute("PRAGMA busy_timeout = 10000")
    if conn.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError:
            pass                                      # e.g. a network drive: keep the default
        migrate(conn, path)
    return conn


class Store:
    """One shared connection for a long-running program (host or simulator), safe to use
    from several threads. Every use holds the lock for one short transaction."""

    def __init__(self, path, clock=time.time):
        self.path = str(path)
        self.clock = clock
        self._lock = threading.RLock()
        self._conn = connect(path, check_same_thread=False) if path != ":memory:" else \
            self._memory()

    @staticmethod
    def _memory():
        conn = sqlite3.connect(":memory:", check_same_thread=False)
        migrate(conn)
        return conn

    @contextmanager
    def tx(self):
        """`with store.tx() as conn:` one transaction; rolled back if the block fails."""
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def read(self, sql, params=()):
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def close(self):
        with self._lock:
            self._conn.close()



def default_path():
    from echobin_core.config import data_dir
    return os.path.join(data_dir(), "echobin.db")


class ConnStore:
    """Lets the services work on a connection that is already open (the dashboard opens
    one per page run). Each tx() is one transaction on it."""

    def __init__(self, conn, clock=time.time):
        self._conn = conn
        self.clock = clock
        self.path = None

    @contextmanager
    def tx(self):
        with self._conn:                           # commits, or rolls back on an error
            yield self._conn

    def read(self, sql, params=()):
        return self._conn.execute(sql, params).fetchall()
