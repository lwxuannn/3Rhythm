"""
Data for the admin pages: fetches what is new and keeps recent query results, so a live
refresh that finds nothing new does not query the database again.

Where new rows come from: the CSV files of echobin_host.py (app.py), or the simulator first
and then the same CSV files (cloud_app.py sets `fetch`).
"""
import os
from collections import namedtuple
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


def refresh():
    """Bring new rows into the database. Cheap when nothing changed."""
    if fetch:
        fetch()
    now = (str(folder()), *map(_stamp, files()), (folder() / "echobin.db").exists())
    if st.session_state.get("synced") == now:
        return
    conn = connect()
    try:
        db.sync(conn, *files())
    finally:
        conn.close()
    st.session_state["synced"] = (*now[:-1], True)


@st.cache_data(max_entries=200, show_spinner=False)
def _query(path, stamp, name, args):
    conn = db.connect(path)
    try:
        return getattr(db, name)(conn, *args)
    finally:
        conn.close()


def get(name, *args):
    """Result of echobin_db.<name>(conn, *args), kept until the database changes."""
    path = folder() / "echobin.db"
    return _query(str(path), _stamp(path), name, args)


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
