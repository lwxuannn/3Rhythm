"""
3Rhythm Dashboard (laptop version).

Run from the repo root (the folder that holds detections.csv and bin_levels.csv):

    streamlit run dashboard/app.py        (password: demo)

Optional: ECHOBIN_ADMIN_PASSWORD=<password> to use another password.
Optional: ECHOBIN_DATA_DIR=<folder> to read the CSVs and keep echobin.db elsewhere.
To show live data from the 3Rhythm Simulator, run dashboard/cloud_app.py (see README).

The pages are in dashboard/app_pages/ and the navigation is in router.py.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import router  # noqa: E402

router.run()
