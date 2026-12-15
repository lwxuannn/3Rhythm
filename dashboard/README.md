# 3Rhythm Dashboard

For the admin only (not for users). Shows how well the sorter is doing and how full each bin is.

> **Live dashboard:** https://echobin-ziwawdotjwcxkuzkahf4yu.streamlit.app/
> Live data from the 3Rhythm Simulator (https://echobin.onrender.com). See "Website version" below.

## What it shows

| Page | Address | What |
|---|---|---|
| Homepage | `/` | Public. What the project does and the Admin Login button |
| Sign in | `/Login` | Admin password |
| Overview | `/Dashboard` | Items detected, classified and rejected, verified accuracy, bin levels, latest items, activity, material distribution |
| Bins | `/Bins` | Current % per bin, status, last update, history, full-bin readings |
| Review | `/Review` | Say what items really were (one at a time or in a table), verified accuracy per material, CSV export |
| Performance | `/Performance` | Materials, rejection rate, verified accuracy and confidence over time, estimate of items in the right bin |
| Alerts | `/Alerts` | Telegram alerts, reminders, worker responses and how fast bins were emptied |
| System | `/System` | Simulator or recorder link, ESP32, last sound, bin sensors, and what needs attention |

### What the numbers mean

- **Classified** = drops sorted into a material bin / all drops. It is *not* accuracy, because the system cannot know what an item really was.
- **Reject rate** = drops sent to the reject bin (model confidence below `CONF_MIN`, default 40%) / all drops.
- **Verified accuracy** = among drops the admin reviewed, the share that ended up in the correct bin. This is the honest accuracy number, but it only exists after someone reviews some drops.
- **In the right bin, estimate** = items in material bins x the share of checked items that belonged there. It needs at least 10 checked items from material bins. Weight and CO2 are not shown because nothing is weighed.
- **ESP32 status** is worked out from the last bin reading or sound that arrived (within 3 minutes), because the ESP32 sends no separate "I am alive" message. With the simulator it says "Simulated".

## Run it

```bash
pip install -r dashboard/requirements.txt
streamlit run dashboard/app.py
```

Run it from the folder where `echobin_host.py live` writes `detections.csv` and `bin_levels.csv`. The dashboard copies new rows into `echobin.db` (SQLite) every time the page refreshes, so nothing needs to change in the host script. Updates run by themselves; the **Live** button at the top changes how often or turns them off. The Review page stays still while you work.

Set your own password with `ECHOBIN_ADMIN_PASSWORD` before starting Streamlit (on the website: an app secret with that name). Without it, the default in `auth.py` is used, which anyone who can read this repository also knows. This is basic protection for a demo, not real security.

## Try it before the hardware works

Run the website version on your laptop with the 3Rhythm Simulator (next section). It shows live data from the 3Rhythm Simulator: drop an item there and it appears on the dashboard.

## Website version (`cloud_app.py`): live data from the 3Rhythm Simulator

`cloud_app.py` is the entry file for Streamlit Community Cloud. It shows the same pages as `app.py`. Only signed-in admin pages contact the simulator, so the homepage opens at once.

| Setting (app secret or environment variable) | Default | What it does |
|---|---|---|
| `ECHOBIN_ADMIN_PASSWORD` | see `auth.py` | Admin password |
| `ECHOBIN_SIM_URL` | `https://echobin.onrender.com` | Address of the 3Rhythm Simulator |

How the link works: the simulator (`sim_demo/sim_server.py`) has a read-only endpoint, `GET /api/dashboard_export`. On every refresh the dashboard (`sim_link.py`) asks it for the new drops, bin levels and alerts only, and copies them into its own `echobin.db`, so nothing is counted twice. With live updates on (the default) every drop or bin-slider change appears within one refresh.

- **Times** are Malaysia time (UTC+8) everywhere: drop times, "x min ago", charts, periods and alerts. "Last update" under the page title is the simulator's own clock at its last successful answer, so it stops when the simulator cannot be reached.
- **No made-up data.** If the simulator is asleep the page says "Waking up the simulator", keeps the last data it received and tries again on every refresh. The free online simulator sleeps after 15 minutes without visitors; opening https://echobin.onrender.com wakes it up in about a minute. When it restarts, its data starts empty and the dashboard starts over too (reviews saved on the website are lost then).
- **Alerts page.** FULL when a bin slider passes 80%, EMPTIED when it goes back to 75% or lower. These rows say "Simulator alert (no Telegram message sent)". If the simulator has Telegram on (its bot token and chat id are set, or it runs with `--telegram`), the page shows the bot's real message log instead (Sent / Failed).

Use it with the simulator on your own laptop:

```bash
python sim_demo/sim_server.py                       # terminal 1
# Windows:  set ECHOBIN_SIM_URL=http://127.0.0.1:8765
export ECHOBIN_SIM_URL=http://127.0.0.1:8765        # terminal 2
python -m streamlit run dashboard/cloud_app.py
```

The public website cannot reach `127.0.0.1` on your laptop, so the website uses the online simulator and a laptop dashboard uses the laptop simulator.

## Files

| File | What it does |
|---|---|
| `app.py`, `cloud_app.py` | Start files: laptop and website |
| `router.py` | Pages, menu and page addresses |
| `app_pages/` | One file per page |
| `shell.py` | Frame of an admin page: header, period, live updates |
| `data.py` | All reading for the pages, cached until the database changes |
| `machine.py`, `sounds.py` | Homepage drawing and the recorded sound waves |
| `theme.py`, `style.css` | Light and dark colours, logo, page header, light / dark switch; all style rules (see `DESIGN.md`) |
| `ui.py`, `charts.py` | Shared cards, bin levels, rows and charts |
| `auth.py` | Password check and log out |
| `telemetry.py` | System status |
| `echobin_db.py`, `alert_stats.py`, `sim_link.py` | Database, alert log, simulator link |
| `tests/` | `python -m unittest discover dashboard/tests` |

## Database

`echobin.db` has three tables: `detections` (one row per drop, with an optional `true_label` from the review), `bin_levels` (at most one reading per bin per minute, plus every FULL alert) and `import_state` (remembers how much of each CSV was imported). Deleting the CSVs does not delete history. Deleting `echobin.db` does, so back it up before the demo.

## Notes

- Bin percentages only appear after each distance sensor is calibrated (`CAL EMPTY <bin>` and `CAL FULL <bin>`).
- Times are the laptop's local time, as written by `echobin_host.py`.
- Add `echobin.db`, `detections.csv` and `bin_levels.csv` to `.gitignore`.
