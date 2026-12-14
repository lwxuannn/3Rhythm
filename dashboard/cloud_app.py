"""
3Rhythm Dashboard website (Streamlit Community Cloud).

Shows live data from the 3Rhythm Simulator (sim_demo/sim_server.py) and runs the normal
dashboard pages on top of it: "Dashboard" (app.py) and "Bin alerts" (pages/Alerts.py).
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
status = sim_link.sync(SIM_URL, SIM_DIR)
status["kind"] = "simulation"
st.session_state["data_source"] = status

# Clear page names in the sidebar (instead of the file names "cloud app" and "Alerts").
page = st.navigation([
    st.Page(str(HERE / "app.py"), title="Dashboard", icon="📊", default=True),
    st.Page(str(HERE / "pages" / "Alerts.py"), title="Bin alerts", icon="🔔"),
])
page.run()
