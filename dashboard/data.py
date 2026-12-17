"""
Data for the admin pages: fetches what is new and keeps recent query results, so a live
refresh that finds nothing new does not query the database again.

Where new rows come from: the CSV files of echobin_host.py (app.py), or the simulator first
and then the same CSV files (cloud_app.py sets `fetch`).
"""
import os
import sqlite3
import threading
import time
from collections import OrderedDict, namedtuple
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

import alert_stats
import echobin_db as db

Period = namedtuple("Period", "name start before bucket")   # before = start of previous period

# label -> (hours back or None for all time, chart bucket size)
PERIODS = {
    "1 hour": (1, "5min"),
    "24 hours": (24, "60min"),
    "7 days": (168, "360min"),
    "30 days": (720, "1D"),
    "All time": (None, "1D"),
}

fetch = None                 # cloud_app.py: function that brings new simulator data


def folder():
    return Path(os.environ.get("ECHOBIN_DATA_DIR", "."))


def files():
    return [folder() / "detections.csv", folder() / "bin_levels.csv"]


def connect():
    return db.connect(folder() / "echobin.db")


def _stamp(path):
    """Changes whenever the file does."""
    try:
        s = Path(path).stat()
        return s.st_mtime_ns, s.st_size
    except FileNotFoundError:
        return None


# Change signature: one small read that moves whenever anything a page shows can change.
# File times alone are not enough: an UPDATE (an alert acknowledged in Telegram) can leave
# echobin.db-wal the same size, and on some systems its time is not updated at once.
SIGNATURE_SQL = """SELECT
  (SELECT max(id) FROM detections), (SELECT max(id) FROM events),
  (SELECT max(id) FROM bin_levels), (SELECT max(id) FROM review_log),
  (SELECT max(id) FROM notifications), (SELECT count(*) FROM notifications WHERE status='pending'),
  (SELECT total(attempts) FROM notifications), (SELECT max(id) FROM collections),
  (SELECT group_concat(id || ':' || status || ':' || coalesce(acknowledged_ts, '') || ':'
                       || coalesce(worker, '') || ':' || coalesce(last_percent, '') || ':'
                       || coalesce(severity, '') || ':' || coalesce(reminders, ''), ',')
     FROM alerts WHERE status != 'resolved'),
  (SELECT count(*) FROM alerts), (SELECT count(*) FROM alerts WHERE status = 'resolved'),
  (SELECT max(epoch) FROM bin_state), (SELECT max(updated_ts) FROM heartbeats)"""
CHECK_TIMEOUT_S = 2          # a locked or missing database answers quickly, never blocks a page


def _signature(path):
    """(ok, signature or error text). Read-only, never creates the database."""
    if not Path(path).exists():
        return False, "echobin.db does not exist yet"
    try:
        conn = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True,
                               timeout=CHECK_TIMEOUT_S)
        try:
            return True, conn.execute(SIGNATURE_SQL).fetchone()
        finally:
            conn.close()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):     # an old database: fall back to the file times
            return True, ("old schema",)
        return False, f"{type(exc).__name__}: {exc}"
    except sqlite3.Error as exc:
        return False, f"{type(exc).__name__}: {exc}"


def refresh():
    """Bring new rows into the database, then check that it can be read. Cheap when nothing
    changed. Never raises: problems are kept in st.session_state["live"] for the page header,
    and the pages keep showing the last data that was read successfully.

    Read-only towards the outside world: no alert is decided and no message is sent here
    (that happens in the host or simulator that receives the readings)."""
    live = st.session_state.setdefault("live", {"ok": None, "last_ok": None, "error": ""})
    live["checked"] = time.time()
    problems = []
    if fetch:
        try:
            fetch()
        except Exception as exc:        # the simulator link must never break the page
            problems.append(f"Live data link failed ({type(exc).__name__})")
        src = st.session_state.get("data_source") or {}
        if not src.get("ok"):
            problems.append(src.get("message") or "The live data could not be reached")
    now = (str(folder()), *map(_stamp, files()), (folder() / "echobin.db").exists())
    # (the CSV import below is a no-op for rows the host already wrote with a detection id)
    if st.session_state.get("synced") != now:
        try:
            conn = connect()
            try:
                db.sync(conn, *files())
            finally:
                conn.close()
            st.session_state["synced"] = (*now[:-1], True)
        except (sqlite3.Error, OSError) as exc:
            problems.append(f"New rows could not be stored ({type(exc).__name__}: {exc})")
    ok, sig = _signature(folder() / "echobin.db")
    if ok:
        st.session_state["db_signature"] = sig
    else:
        problems.append(f"The database could not be read ({sig})")
    live["db_ok"] = ok
    live["ok"] = not problems
    live["error"] = "; ".join(problems)
    if not problems:
        live["last_ok"] = live["checked"]
    return live["ok"]


@st.cache_data(max_entries=200, ttl=600, show_spinner=False)
def _query(path, stamp, name, args):
    conn = db.connect(path)
    try:
        return getattr(db, name)(conn, *args)
    finally:
        conn.close()


def db_stamp():
    """Changes whenever the database does: the file times (with WAL, new rows sit in
    echobin.db-wal until a checkpoint, so that file counts too) and the change signature
    read by refresh()."""
    path = folder() / "echobin.db"
    return (_stamp(path), _stamp(path.with_name("echobin.db-wal")),
            st.session_state.get("db_signature"))


_last_good = OrderedDict()           # (path, name, args) -> last result read successfully
_last_good_lock = threading.Lock()
LAST_GOOD_MAX = 300


def get(name, *args):
    """Result of echobin_db.<name>(conn, *args), kept until the database changes.
    If the database cannot be read right now, the last result read successfully is shown
    (the page header then says the data may be out of date); without one, the error is raised
    for shell.show to report."""
    path = str(folder() / "echobin.db")
    key = (path, name, repr(args))
    live = st.session_state.get("live") or {}
    if live.get("db_ok") is False:
        with _last_good_lock:
            if key in _last_good:
                return _last_good[key]
    try:
        result = _query(path, db_stamp(), name, args)
    except (sqlite3.Error, OSError):
        with _last_good_lock:
            if key in _last_good:
                live["ok"] = False
                return _last_good[key]
        raise
    with _last_good_lock:
        _last_good[key] = result
        _last_good.move_to_end(key)
        while len(_last_good) > LAST_GOOD_MAX:
            _last_good.popitem(last=False)
    return result


def simulator_mode():
    return bool(st.session_state.get("data_source"))


def alert_action(alert_id, action, by):
    """Acknowledge / start emptying / resolve. Laptop: straight into the shared database
    (the host's Telegram bot sends the message). Website: through the simulator, which owns
    the alert. Returns (ok, message)."""
    src = st.session_state.get("data_source")
    if src:
        import sim_link
        return sim_link.admin_action(src["url"], alert_id, action, by)
    from echobin_core.alerts import AlertEngine
    from echobin_core.store import ConnStore
    conn = connect()
    try:
        engine = AlertEngine(ConnStore(conn), channel_enabled=None)
        do = {"acknowledge": engine.acknowledge, "start": engine.start_emptying,
              "resolve": engine.resolve}[action]
        return do(int(alert_id), by)
    finally:
        conn.close()


def database_check():
    """(ok, detail): can the dashboard open and read echobin.db right now?"""
    import sqlite3
    try:
        conn = connect()
        try:
            n = conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0]
            version = conn.execute("PRAGMA user_version").fetchone()[0]
        finally:
            conn.close()
        return True, f"echobin.db readable, schema version {version}, {n} detections"
    except sqlite3.Error as exc:
        return False, f"{type(exc).__name__}: {exc}"


def period():
    """The chosen period. Starts on a whole minute, so results can be reused within it."""
    name = st.session_state.get("dashboard_period") or "24 hours"
    hours, bucket = PERIODS[name]
    if hours is None:
        return Period(name, None, None, bucket)
    now = datetime.now().replace(second=0)
    start, before = (now - timedelta(hours=h) for h in (hours, 2 * hours))
    return Period(name, start.strftime(db.TS_FORMAT), before.strftime(db.TS_FORMAT), bucket)


@st.cache_data(max_entries=20, show_spinner=False)
def _alerts(path, stamp):
    return alert_stats.load(path)


def alerts() -> pd.DataFrame:
    """The Telegram alert log."""
    path = folder() / "telegram_alerts.csv"
    return _alerts(str(path), _stamp(path))
