"""Dashboard page: live sorting results, bins, review, impact and system status."""
import os
import time
from collections import namedtuple
from pathlib import Path

import streamlit as st

import alert_stats
import auth
import echobin_db as db
import theme
import ui
from views import bins, impact, overview, review, system

auth.require_login(auth.DASHBOARD_PAGE)

DATA_DIR = Path(os.environ.get("ECHOBIN_DATA_DIR", "."))
FILES = [DATA_DIR / "detections.csv", DATA_DIR / "bin_levels.csv"]

# label -> (hours back or None for all time, chart bucket size)
PERIODS = {
    "Last hour": (1, "5min"),
    "Last 24 hours": (24, "60min"),
    "Last 7 days": (168, "360min"),
    "Last 30 days": (720, "1D"),
    "All time": (None, "1D"),
}
Period = namedtuple("Period", "name start before bucket")   # before = start of previous period

if theme.page_header("Dashboard", "Sorting results, bins and system status"):
    auth.sign_out()
theme.source_notice()

conn = db.connect(DATA_DIR / "echobin.db")
db.sync(conn, *FILES)
source = theme.data_source()
levels = db.latest_levels(conn)

full = [f"{n.title()} ({levels[n]['percent']}%)" for n in db.BIN_ORDER
        if ui.bin_status(levels.get(n))[0] == "bad"]
if full:
    st.error(f"**{'Bins' if len(full) > 1 else 'Bin'} to empty now:** {', '.join(full)}",
             icon=":material/delete:")

# ---------------------------------------------------------- dashboard controls
st.session_state.setdefault("dashboard_period", "Last 24 hours")
st.session_state.setdefault("live_mode", True)
st.session_state.setdefault("refresh_every", 5)
with st.container(key="card_controls", horizontal=True, vertical_alignment="center", gap="medium"):
    name = st.selectbox("Period", list(PERIODS), key="dashboard_period", width=190,
                        label_visibility="collapsed")
    live = st.toggle("Live mode", key="live_mode", width="content",
                     help="Reload the data by itself, so new items appear without clicking.")
    every = st.slider("Refresh every", 3, 60, key="refresh_every", format="Every %d s", width=220,
                      disabled=not live, label_visibility="collapsed")
    if st.button("Refresh now", key="refresh_now", icon=":material/refresh:"):
        st.rerun()
hours, bucket = PERIODS[name]
period = Period(name, db.since(hours), db.since(hours * 2) if hours else None, bucket)

if not db.last_events(conn)["detection"] and not levels:
    if source:
        st.info("**No items yet.** Drop an item in the 3Rhythm Simulator and move its bin-level "
                "sliders. With Live mode on, they appear here within one refresh.",
                icon=":material/inbox:")
    else:
        st.info("**No data yet.** Start echobin_host.py in live mode, or run "
                "dashboard/cloud_app.py to see live data from the 3Rhythm Simulator.",
                icon=":material/inbox:")

tabs = st.tabs(["Overview", "Bins", "Review", "Impact", "System"])
with tabs[0]:
    overview.show(conn, period)
with tabs[1]:
    bins.show(conn, period, levels)
with tabs[2]:
    review.show(conn, period)
with tabs[3]:
    impact.show(conn, period)
with tabs[4]:
    system.show(conn, source, FILES,
                alert_stats.summary(alert_stats.load(DATA_DIR / "telegram_alerts.csv")))

if live:
    time.sleep(every)
    st.rerun()
