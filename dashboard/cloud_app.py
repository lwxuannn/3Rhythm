"""
3Rhythm Dashboard website (Streamlit Community Cloud).

Runs the same pages as app.py (homepage, sign-in, Dashboard, Bin alerts; see router.py)
with live data from the 3Rhythm Simulator (sim_demo/sim_server.py).
It never shows made-up data: if the simulator is asleep it says so, keeps the last data it
received and tries again on the next refresh.

Main file path to use when deploying:  dashboard/cloud_app.py
Secrets (optional) in the app's settings:
    ECHOBIN_ADMIN_PASSWORD = "..."                        # default password: demo
    ECHOBIN_SIM_URL = "https://echobin.onrender.com"      # default

With the simulator on your own laptop:
    python sim_demo/sim_server.py                          (terminal 1)
    set ECHOBIN_SIM_URL=http://127.0.0.1:8765              (Windows, terminal 2)
    python -m streamlit run dashboard/cloud_app.py         (password: demo)
"""
import os
import sys
import tempfile
import time
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import router  # noqa: E402
import sim_link  # noqa: E402

# Every time on the pages is Malaysia time, also when the server runs in UTC
# (Streamlit Cloud, Render). On Windows tzset does not exist; a Malaysian laptop is
# already on Malaysia time.
os.environ["TZ"] = "Asia/Kuala_Lumpur"
if hasattr(time, "tzset"):
    time.tzset()

SIM_URL = os.environ.get("ECHOBIN_SIM_URL", "https://echobin.onrender.com").strip()
SIM_DIR = Path(tempfile.gettempdir()) / "echobin_simulator"

os.environ["ECHOBIN_DATA_DIR"] = str(SIM_DIR)


def fetch_simulator_data():
    """Only runs for signed-in admins, so the homepage never waits for the simulator."""
    if "data_source" in st.session_state:
        status = sim_link.sync(SIM_URL, SIM_DIR)
    else:
        with st.spinner("Connecting to the simulator..."):
            status = sim_link.sync(SIM_URL, SIM_DIR)
    status["kind"] = "simulation"
    st.session_state["data_source"] = status


router.run(before_admin_page=fetch_simulator_data)
