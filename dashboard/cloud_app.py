"""
EchoBin dashboard for a public website (Streamlit Community Cloud).

A website cannot read the CSV files on your laptop, so this wrapper fills the dashboard
with FAKE demo data and then runs the normal dashboard (app.py) on top of it.
The numbers you see online are NOT real sorter results.

Main file path to use when deploying:  dashboard/cloud_app.py
Secret to set in the app's settings:   ECHOBIN_ADMIN_PASSWORD = "choose-a-password"
"""
import csv
import os
import runpy
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEMO_DIR = Path(os.environ.get("ECHOBIN_DATA_DIR") or Path(tempfile.gettempdir()) / "echobin_demo")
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


os.environ["ECHOBIN_DATA_DIR"] = str(DEMO_DIR)
ensure_demo_data()
sys.path.insert(0, str(HERE))
runpy.run_path(str(HERE / "app.py"), run_name="__main__")
