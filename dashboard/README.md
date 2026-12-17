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
| Review | `/Review` | Confirm, correct or flag ("Can't tell") what items really were, low-confidence filter, review history, verified dataset export |
| History | `/History` | Every detection with its id, sorting status and review; select one for its audit trail |
| Performance | `/Performance` | Materials, rejection rate, verified accuracy, confidence, precision/recall/F1 from verified items |
| Alerts | `/Alerts` | Open alerts with Acknowledge / Emptying in progress / Mark emptied, alert history, Telegram delivery log |
| System | `/System` | Health of every component from heartbeats (Online, Stale, Offline, Error, Unknown, Not available), service errors |
| Reports | `/Reports` | Date range summary in the Telegram report format, detections per day, CSV/ZIP export of every table |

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

### Live updates (no browser refresh needed)

Every admin page except Review and Reports updates by itself every **3 seconds**: bin levels, new
alerts, "I'm on it" from Telegram, emptying in progress and done, new detections (History) and
component health. Only the page body is a Streamlit fragment (`@st.fragment(run_every=3)` in
`shell.py`); the menu, header and controls are not re-run, and the fragment only runs while the
browser tab is connected.

- **Reads only.** A live update reads the database (and, on the website, asks the simulator for
  new rows). It never decides an alert or sends a Telegram message; those happen in the host or
  simulator that receives the bin reading, whether or not a dashboard is open.
- **Never stale.** Results are cached until the database changes. "Changes" is judged by the file
  times *and* by one small read-only query (`data.SIGNATURE_SQL`) that also notices updates that
  add no rows, such as an alert being acknowledged.
- **Honest indicator.** Under the page title: `LIVE · Connected`, the time of the last
  *successful* read, and how often it updates. If the database or the simulator cannot be read,
  it says `Not live`, keeps showing the last data that was read, and warns that it may be out of
  date. It tries again by itself.
- **History** keeps the item you selected (by its id) while new items arrive at the top.

Set your own password with `ECHOBIN_ADMIN_PASSWORD` before starting Streamlit (on the website: an app secret with that name). Without it, the default in `auth.py` is used, which anyone who can read this repository also knows. This is basic protection for a demo, not real security.

## Try it before the hardware works

Run the website version on your laptop with the 3Rhythm Simulator (next section). It shows live data from the 3Rhythm Simulator: drop an item there and it appears on the dashboard.

## Website version (`cloud_app.py`): live data from the simulator or the real hardware

`cloud_app.py` is the entry file for Streamlit Community Cloud. It shows the same pages as `app.py`. Only signed-in admin pages contact the simulator, so the homepage opens at once.

| Setting (app secret or environment variable) | Default | What it does |
|---|---|---|
| `ECHOBIN_ADMIN_PASSWORD` | see `auth.py` | Admin password |
| `ECHOBIN_SIM_URL` | `https://echobin.onrender.com` | Where the data comes from: the 3Rhythm Simulator, or the private address the hardware laptop shows when it shares its data |

How the link works: the simulator (`sim_demo/sim_server.py`) has a read-only endpoint, `GET /api/dashboard_export`. On every refresh the dashboard (`sim_link.py`) asks it for the new drops, bin levels and alerts only, and copies them into its own `echobin.db`, so nothing is counted twice. With live updates on (the default) every drop or bin-slider change appears within one refresh.

- **Times** are Malaysia time (UTC+8) everywhere: drop times, "x min ago", charts, periods and alerts. "Last update" under the page title is the simulator's own clock at its last successful answer, so it stops when the simulator cannot be reached.
- **No made-up data.** If the simulator is asleep the page says "Waking up the simulator", keeps the last data it received and tries again on every refresh. The free online simulator sleeps after 15 minutes without visitors; opening https://echobin.onrender.com wakes it up in about a minute. When it restarts, its data starts empty and the dashboard starts over too (reviews saved on the website are lost then).
- **Alerts page.** The simulator's alert lifecycle and delivery log are copied as they are: "Sent" only when Telegram accepted the message, "Not sent: Telegram off" when the simulator has no bot token. An older simulator without the shared services still gets the old view.

**Real hardware.** Set `ECHOBIN_SIM_URL` to the address shown by the hardware laptop, at the top of the app's secrets. The website then shows only real drops and bin levels and says "real hardware" instead of "simulator". Delete the line to go back to the simulator.

- The address works like a password, so the pages never show it. It changes each time the laptop starts sharing again.
- The laptop must be on, online and sharing. If it is not, the page says so and keeps the last data it received.
- Review items on the laptop dashboard. Answers given on the website stay in its own copy, which starts over when an item is reviewed on the laptop or the app restarts.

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
| `data.py` | All reading for the pages, cached until the database changes; last good data if a read fails |
| `machine.py`, `sounds.py` | Homepage drawing and the recorded sound waves |
| `theme.py`, `style.css` | Light and dark colours, logo, page header, light / dark switch; all style rules (see `DESIGN.md`) |
| `ui.py`, `charts.py` | Shared cards, bin levels, rows and charts |
| `auth.py` | Password check and log out |
| `telemetry.py` | System evidence worked out from data age |
| `echobin_db.py`, `alert_stats.py`, `sim_link.py` | Database, alert log, simulator link |
| `tests/` | `python -m unittest discover dashboard/tests` |

## Database

`echobin.db` is shared with `echobin_host.py live` and the simulator. The schema, its automatic
upgrade (with a backup copy first) and every table are described in `echobin_core/store.py` and
[docs/ARCHITECTURE_AND_AUDIT.md](../docs/ARCHITECTURE_AND_AUDIT.md). The CSV files are still
imported (rows the host already wrote are skipped by their detection id). Deleting `echobin.db`
deletes history, so back it up before the demo.

## Alert actions on the website

On the laptop (`app.py`) the Alerts page writes straight into the shared database and the host's
Telegram bot announces the change. On the website the simulator owns the alerts, so the buttons
call the simulator: set the same `ECHOBIN_ADMIN_API_KEY` as an app secret and in the simulator's
environment. Without it the buttons are disabled and say why; workers can still press "I'm on it"
in Telegram.

## Notes

- Bin percentages only appear after each distance sensor is calibrated (`CAL EMPTY <bin>` and `CAL FULL <bin>`).
- Times are the laptop's local time, as written by `echobin_host.py`.
- Add `echobin.db`, `detections.csv` and `bin_levels.csv` to `.gitignore`.
