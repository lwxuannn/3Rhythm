# EchoBin admin dashboard

For the admin only (not for users). Shows how well the sorter is doing and how full each bin is.

> **Live dashboard:** https://echobin-ziwawdotjwcxkuzkahf4yu.streamlit.app/
> The website version (`cloud_app.py`) shows **simulated** data from the online sorting simulation (https://echobin.onrender.com), clearly labelled. See "Website version" below.

## What it shows

| Where | What |
|---|---|
| Overview | Total drops, **success rate**, **reject rate**, verified accuracy, drops over time, where items went, model confidence |
| Bin fullness | Current % per bin (glass, metal, plastic, paper, reject), history, full-bin alerts |
| Review & export | Tell the dashboard what recent items really were, then download everything as CSV |

### What the numbers mean

- **Success rate** = drops sorted into a material bin / all drops. It is *not* accuracy, because the system cannot know what an item really was.
- **Reject rate** = drops sent to the reject bin (model confidence below `CONF_MIN`, default 40%) / all drops.
- **Verified accuracy** = among drops the admin reviewed, the share that ended up in the correct bin. This is the honest accuracy number, but it only exists after someone reviews some drops.

## Run it

```bash
pip install -r dashboard/requirements.txt

# Windows:  set ECHOBIN_ADMIN_PASSWORD=choose-a-password
export ECHOBIN_ADMIN_PASSWORD=choose-a-password

streamlit run dashboard/app.py
```

Run it from the folder where `echobin_host.py live` writes `detections.csv` and `bin_levels.csv`. The dashboard copies new rows into `echobin.db` (SQLite) every time the page refreshes, so nothing needs to change in the host script. Turn on **Live mode** in the sidebar to refresh automatically.

The dashboard refuses to start without `ECHOBIN_ADMIN_PASSWORD`. This is basic protection for a demo on your own laptop or LAN, not for the open internet.

## Try it before the hardware works

```bash
python dashboard/make_demo_data.py --out demo_data --days 3
# Windows:  set ECHOBIN_DATA_DIR=demo_data
export ECHOBIN_DATA_DIR=demo_data
streamlit run dashboard/app.py
```

The demo data is fake. Keep it in its own folder.

## Website version (`cloud_app.py`), linked to the simulation

`cloud_app.py` is the entry file for Streamlit Community Cloud. It picks the data source, then shows two pages in the sidebar: **Dashboard** (`app.py`) and **Bin alerts** (`pages/Alerts.py`).

| Setting (app secret or environment variable) | Default | What it does |
|---|---|---|
| `ECHOBIN_ADMIN_PASSWORD` | none (required) | Admin password |
| `ECHOBIN_DATA_SOURCE` | `simulation` | `simulation` = live data from the sorting simulation, `demo` = the old fake data |
| `ECHOBIN_SIM_URL` | `https://echobin.onrender.com` | Address of the simulation server |

How the link works: the simulation server (`sim_demo/sim_server.py`) has a read-only endpoint, `GET /api/dashboard_export`. Every few seconds the dashboard (`sim_link.py`) asks it for new drops and bin levels and copies them into its own `echobin.db`. Turn on **Live mode** (on by default with the simulation) and every drop or bin-slider change in the simulation appears within a few seconds. FULL alerts (slider above 80%) and EMPTIED (back to 75% or lower) appear on the Bin alerts page.

Everything shown is labelled **SIMULATED DATA**. The free online simulation sleeps after 15 minutes without visitors; the dashboard then says "simulation not reachable" until someone opens https://echobin.onrender.com and it wakes up (about a minute). When the simulation restarts, its data starts empty and the dashboard starts over too.

Use it with the simulation on your own laptop:

```bash
python sim_demo/sim_server.py                       # terminal 1
# Windows:  set ECHOBIN_SIM_URL=http://127.0.0.1:8765   and   set ECHOBIN_ADMIN_PASSWORD=...
export ECHOBIN_SIM_URL=http://127.0.0.1:8765        # terminal 2
export ECHOBIN_ADMIN_PASSWORD=choose-a-password
python -m streamlit run dashboard/cloud_app.py
```

The public website cannot reach `127.0.0.1` on your laptop, so the website uses the online simulation and a laptop dashboard uses the laptop simulation.

## Look and feel

`theme.py` holds the light and dark colours, fonts and card styles for every page; `charts.py` holds the charts. The light/dark switch in the sidebar is remembered when you move between pages.

## Database

`echobin.db` has three tables: `detections` (one row per drop, with an optional `true_label` from the review), `bin_levels` (at most one reading per bin per minute, plus every FULL alert) and `import_state` (remembers how much of each CSV was imported). Deleting the CSVs does not delete history. Deleting `echobin.db` does, so back it up before the demo.

## Notes

- Bin percentages only appear after each distance sensor is calibrated (`CAL EMPTY <bin>` and `CAL FULL <bin>`).
- Times are the laptop's local time, as written by `echobin_host.py`.
- Add `echobin.db`, `detections.csv`, `bin_levels.csv` and `demo_data/` to `.gitignore`.
