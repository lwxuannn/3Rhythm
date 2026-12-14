# EchoBin admin dashboard

For the admin only (not for users). Shows how well the sorter is doing and how full each bin is.

> **Live dashboard:** https://echobin-ziwawdotjwcxkuzkahf4yu.streamlit.app/ (password: `demo`)
> Live data from the EchoBin simulator (https://echobin.onrender.com). See "Website version" below.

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
streamlit run dashboard/app.py        # password: demo
```

Run it from the folder where `echobin_host.py live` writes `detections.csv` and `bin_levels.csv`. The dashboard copies new rows into `echobin.db` (SQLite) every time the page refreshes, so nothing needs to change in the host script. Turn on **Live mode** in the Dashboard controls card to refresh automatically.

The password is `demo` (shown on the login page). To use another one, set `ECHOBIN_ADMIN_PASSWORD` before starting Streamlit (on the website: an app secret with that name); the login page then stops showing the hint. This is basic protection for a demo, not real security.

## Try it before the hardware works

Run the website version on your laptop with the EchoBin simulator (next section). It shows live data from the EchoBin simulator: drop an item there and it appears on the dashboard.

## Website version (`cloud_app.py`): live data from the EchoBin simulator

`cloud_app.py` is the entry file for Streamlit Community Cloud. It shows two pages in the sidebar: **Dashboard** (`app.py`) and **Bin alerts** (`pages/Alerts.py`).

| Setting (app secret or environment variable) | Default | What it does |
|---|---|---|
| `ECHOBIN_ADMIN_PASSWORD` | `demo` | Admin password |
| `ECHOBIN_SIM_URL` | `https://echobin.onrender.com` | Address of the EchoBin simulator |

How the link works: the simulator (`sim_demo/sim_server.py`) has a read-only endpoint, `GET /api/dashboard_export`. On every refresh the dashboard (`sim_link.py`) asks it for the new drops, bin levels and alerts only, and copies them into its own `echobin.db`, so nothing is counted twice. With **Live mode** on (the default, in the Dashboard controls card) every drop or bin-slider change appears within one refresh.

- **Times** are Malaysia time (UTC+8) everywhere: drop times, "x min ago", charts, periods and alerts. "Updated" in the title is the simulator's own clock at its last successful answer, so it stops when the simulator cannot be reached.
- **No made-up data.** If the simulator is asleep the page says "Waking up the simulator", keeps the last data it received and tries again on every refresh. The free online simulator sleeps after 15 minutes without visitors; opening https://echobin.onrender.com wakes it up in about a minute. When it restarts, its data starts empty and the dashboard starts over too (reviews saved on the website are lost then).
- **Bin alerts.** FULL when a bin slider passes 80%, EMPTIED when it goes back to 75% or lower. These rows say "Simulator alert (no Telegram message sent)". If the simulator runs with `--telegram`, the page shows the bot's real message log instead (Sent / Failed).

Use it with the simulator on your own laptop:

```bash
python sim_demo/sim_server.py                       # terminal 1
# Windows:  set ECHOBIN_SIM_URL=http://127.0.0.1:8765
export ECHOBIN_SIM_URL=http://127.0.0.1:8765        # terminal 2
python -m streamlit run dashboard/cloud_app.py      # password: demo
```

The public website cannot reach `127.0.0.1` on your laptop, so the website uses the online simulator and a laptop dashboard uses the laptop simulator.

## Look and feel

`theme.py` holds the light and dark colours, fonts, cards, the profile box and the sun/moon switch (top right of every page, remembered between pages); `charts.py` holds the charts; `auth.py` the sign-in card; `sim_link.py` the link to the simulator.

## Database

`echobin.db` has three tables: `detections` (one row per drop, with an optional `true_label` from the review), `bin_levels` (at most one reading per bin per minute, plus every FULL alert) and `import_state` (remembers how much of each CSV was imported). Deleting the CSVs does not delete history. Deleting `echobin.db` does, so back it up before the demo.

## Notes

- Bin percentages only appear after each distance sensor is calibrated (`CAL EMPTY <bin>` and `CAL FULL <bin>`).
- Times are the laptop's local time, as written by `echobin_host.py`.
- Add `echobin.db`, `detections.csv` and `bin_levels.csv` to `.gitignore`.
