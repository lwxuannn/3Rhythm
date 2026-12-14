"""
EchoBin dashboard for a public website (Streamlit Community Cloud).

A website cannot read the CSV files on a laptop, so this wrapper chooses where the data
comes from and then runs the normal dashboard (app.py) and the Alerts page on top of it.

Data sources (secret / environment variable ECHOBIN_DATA_SOURCE):
  simulation  (default)  live SIMULATED data from the EchoBin sorting simulation at
                         ECHOBIN_SIM_URL (default https://echobin.onrender.com).
                         Every drop and bin-slider change there shows up here.
  demo                   the old FAKE demo data (3 days of made-up drops).

Main file path to use when deploying:  dashboard/cloud_app.py
Secrets to set in the app's settings (optional; the password is "demo" without it):
    ECHOBIN_ADMIN_PASSWORD = "choose-a-password"
    ECHOBIN_SIM_URL = "https://echobin.onrender.com"      # optional

To use it with the simulation on your own laptop:
    python sim_demo/sim_server.py                          (terminal 1)
    set ECHOBIN_SIM_URL=http://127.0.0.1:8765              (Windows, terminal 2)
    python -m streamlit run dashboard/cloud_app.py         (password: demo)
"""
import csv
import html
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sim_link  # noqa: E402
import theme  # noqa: E402

SOURCE = os.environ.get("ECHOBIN_DATA_SOURCE", "simulation").strip().lower()
SIM_URL = os.environ.get("ECHOBIN_SIM_URL", "https://echobin.onrender.com").strip()
TMP = Path(tempfile.gettempdir())
DEMO_DIR = Path(os.environ.get("ECHOBIN_DATA_DIR") or TMP / "echobin_demo")
SIM_DIR = TMP / "echobin_simulation"
MAX_AGE_SECONDS = 6 * 3600          # fake data is made "relative to now", so refresh it now and then


def write_sample_alerts(folder):
    """A few fake Telegram alerts so the Alerts page has something to show."""
    now = datetime.now().replace(microsecond=0)
    t = lambda minutes_ago: (now - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M:%S")
    rows = [
        [t(190), "FULL", "glass", 82, 1, ""],
        [t(185), "ACK", "glass", 83, 1, "Aisha"],
        [t(150), "EMPTIED", "glass", 6, 1, "Aisha"],
        [t(120), "FULL", "plastic", 81, 1, ""],
        [t(90), "REMINDER", "plastic", 84, 1, ""],
        [t(84), "ACK", "plastic", 84, 1, "Ben"],
        [t(60), "EMPTIED", "plastic", 4, 1, "Ben"],
        [t(25), "FULL", "paper", 85, 1, ""],
    ]
    with open(folder / "telegram_alerts.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["time", "kind", "bin", "percent", "delivered", "by"])
        w.writerows(rows)


def ensure_demo_data():
    csv_path = DEMO_DIR / "detections.csv"
    fresh = csv_path.exists() and time.time() - csv_path.stat().st_mtime < MAX_AGE_SECONDS
    if fresh:
        return
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    for name in ("detections.csv", "bin_levels.csv", "echobin.db", "telegram_alerts.csv"):
        (DEMO_DIR / name).unlink(missing_ok=True)          # start the database from scratch too
    subprocess.run([sys.executable, str(HERE / "make_demo_data.py"),
                    "--out", str(DEMO_DIR), "--days", "3"], check=True)
    write_sample_alerts(DEMO_DIR)


def use_simulation():
    status = sim_link.sync(SIM_URL, SIM_DIR)
    link = html.escape(SIM_URL)
    a = f'<a href="{link}" target="_blank">{link}</a>'
    if status["ok"]:
        banner = (f"<b>🧪 Simulated data.</b> Everything on this page comes live from the "
                  f"EchoBin sorting simulation at {a} (recorded sounds classified by the AI "
                  f"model, bin levels from sliders). It is not from the real bin.")
        sidebar = f"Source: simulation · last update {status['last_ok'][11:]}"
    else:
        since = f" Showing data up to {status['last_ok'][11:]}." if status["last_ok"] else ""
        banner = (f"<b>🧪 Simulated data · simulation not reachable.</b> Open {a} to wake it "
                  f"up (the free server sleeps after 15 minutes and needs about a minute "
                  f"to start).{since}")
        sidebar = f"Source: simulation (not reachable: {status['error'][:80]})"
    return {"kind": "simulation", "ok": status["ok"], "banner": banner, "sidebar": sidebar}


if SOURCE == "demo":
    ensure_demo_data()
    os.environ["ECHOBIN_DATA_DIR"] = str(DEMO_DIR)
    st.session_state["data_source"] = {
        "kind": "demo", "ok": True, "sidebar": "Source: fake demo data",
        "banner": "<b>Fake demo data.</b> These numbers are made up so the dashboard can be "
                  "tried online. They are NOT real sorter results."}
else:
    os.environ["ECHOBIN_DATA_DIR"] = str(SIM_DIR)
    st.session_state["data_source"] = use_simulation()

# Clear page names in the sidebar (instead of the file names "cloud app" and "Alerts").
page = st.navigation([
    st.Page(str(HERE / "app.py"), title="Dashboard", icon="📊", default=True),
    st.Page(str(HERE / "pages" / "Alerts.py"), title="Bin alerts", icon="🔔"),
])
page.run()
