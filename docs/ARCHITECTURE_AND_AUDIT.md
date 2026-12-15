# 3Rhythm: architecture, audit and December 2026 improvements

This document records the software audit of 3Rhythm (formerly EchoBin), the architecture after
the improvements, and what is still not verified. Everything marked **verified** was run in
automated tests or by hand on a laptop; nothing here was tested on the physical ESP32, servos or
sensors.

## 1. Data flow after the change

```
 ESP32-S3 + INMP441 ──UDP audio──► echobin_host.py live ─┐
 ESP32 LEVEL/FULL/SORTED ─UDP 5007─►                     │
                                                         ├─► echobin_core (shared services)
 3Rhythm Simulator (sim_demo/sim_server.py) ─────────────┘        │
   recorded WAVs, live mic, bin sliders                           │
                                                                  ▼
                                              echobin.db (SQLite, WAL, schema v2)
                       detections · events · review_log · bin_levels · bin_state · alerts
                       notifications (outbox + delivery log) · collections · heartbeats
                                                                  │
               ┌──────────────────────────────┬───────────────────┴─────────────┐
               ▼                              ▼                                 ▼
   Telegram bot (echobin_telegram.py)   Streamlit dashboard               Reports / exports
   delivers pending notifications,      app.py reads the same file;       (dashboard Reports
   records sent/failed, handles         cloud_app.py copies every table   page, /report in
   "I'm on it", /status, /report        from the simulator over HTTP      Telegram)
```

The laptop host and the simulator now call the **same functions** for everything that matters:

| Step | Function (echobin_core/services.py) |
|---|---|
| Item classified | `record_detection` (detection id, all class scores, low-confidence flag, audit events) |
| SORT command sent / not sent | `sort_sent` |
| ESP32 reports `SORTED <bin>` | `confirm_sort` (servo sequence confirmed; not proof the item fell in) |
| No confirmation within 15 s | `expire_unconfirmed` |
| Bin reading | `record_level` → `AlertEngine.evaluate` in the same transaction |
| Something failed | `report_error` (error event + component heartbeat) |
| Component alive | `heartbeat` |
| Admin answer | `review` (original guess kept, every change in `review_log`) |

Alert decisions run in the program that **receives the reading** (host or simulator). Nothing
depends on somebody having a Streamlit page open.

## 2. Initial audit (what was found)

### What worked
- Audio streaming, impact detection and classification in `echobin_host.py live` (by code
  reading; the hardware was not available).
- The simulator: WAV classification with the real model (or labelled scripted mode), bin
  sliders, Wokwi bridge, online deployment on Render.
- Dashboard: sign-in, overview, bins, review (true labels kept apart from the model's guess),
  confusion table, verified accuracy, CSV exports, Telegram alert log, system page judged from
  data age. The alert lifecycle tests in `sim_demo/test_telegram_alerts.py` passed.

### Telegram root cause (the reported bug)
The dashboard showed the new percentage but no alert arrived because **the online simulator never
started the Telegram bot**: it only did so with `--telegram`, Render starts it with `--public`
only, and `online_demo/` did not contain `echobin_telegram.py`. The dashboard itself never sends
Telegram; it only copied the simulator's log. This was fixed on the branch
`fix-simulator-telegram-bin-alerts` (bot on when the token and chat id are set) and is included
in this work. **Real delivery still needs the two values in Render's Environment**, and was not
verified with real credentials.

### Partly working / weak
- **Alert state lived only in memory** (`WorkerNotifier.state`). A restart forgot open alerts,
  the dashboard could not see or change them, and "acknowledged / emptying / resolved" did not
  exist as records.
- **Conflicting thresholds**: the bot re-armed at 30%, the firmware and the dashboard's derived
  "emptied" rows at 75%; the 80% limit and the 40% reject threshold were copied in five files.
- **Delivery log only in a CSV** next to whichever program ran the bot; failures were printed,
  not stored with a reason the dashboard could show.
- **No heartbeats**: the System page could only infer the ESP32 from data age; the classifier,
  Telegram, audio receiver and servo controller had no status at all.
- **Sort confirmation discarded**: the firmware already sends `SORTED <bin>` after its servo
  sequence, but the host printed it as unknown telemetry.
- **No detection id or audit trail**; class scores were thrown away after the console print.
- **No "ambiguous" review**, no review history, no precision/recall/F1, no verified dataset
  export, no emptying records, no reports page, no date-range export.
- **Classifier errors** in `live` would have crashed the loop; in the simulator they were only
  returned to the browser.
- SQLite opened with default settings (rollback journal), no schema version, no migration path
  or backup, and no runtime data in `.gitignore` (`echobin.db`, CSV logs).

### Deployment limitations
- **Streamlit Community Cloud has no background worker.** The dashboard there cannot send
  Telegram or evaluate alerts on a timer. This is why decisions live in the host/simulator.
- **Render free plan sleeps after ~15 minutes without traffic.** While asleep it sends nothing,
  including reminders, and its disk is wiped on restart (the website then starts its copy over).
  An always-on instance (paid plan) or a laptop running `echobin_host.py live` is needed for
  continuous monitoring. An uptime pinger keeps a free instance awake but is a workaround.
- Only one program may poll one bot token (Telegram returns 409 otherwise).

## 3. What was implemented

| Area | What | Where |
|---|---|---|
| Shared services | One package used by host, simulator, dashboard and bot | `echobin_core/` |
| Configuration | All thresholds/timeouts in one place, env overrides, bad values ignored with a warning | `echobin_core/config.py` |
| Database | WAL + busy timeout, schema version 2, additive migration, automatic backup before upgrading a file with data, `ConnStore` for the dashboard | `echobin_core/store.py` |
| Alert lifecycle | `new → acknowledged → in_progress → resolved`, one alert per filling, reminders, severity HIGH/CRITICAL (no extra message), re-arm only after a reading ≤ 30%, manual resolve | `echobin_core/alerts.py` |
| Notification outbox | Every message is a row: `pending → sent/failed` with Telegram's message id or the reason; `not_configured` when no bot runs; `expired` if nobody could send it within 60 min | `alerts.py`, `echobin_telegram.py` |
| Telegram | Messages carry alert id, severity, fullness, time, action; "I'm on it" → emptying in progress; dashboard actions are announced; `/report`, optional daily report hour; heartbeats | `echobin_telegram.py` |
| Health | Online / Stale / Offline / Error / Unknown / Not available per component, from heartbeats with timeouts; event-driven parts follow their reporting program | `echobin_core/health.py`, System page |
| Classification | Scores stored, low-confidence flag (< 60%, configurable) without changing the 40% reject rule, invalid output refused, inference errors logged and the item not sorted | `services.py`, host, simulator |
| Review | Confirm / correct / "Can't tell" (ambiguous), review history, verified dataset CSV | Review page |
| Metrics | Precision, recall, F1, confusion, common mistakes from verified items only; warning below 10 | `echobin_core/metrics.py`, Performance page |
| Audit trail | Detection id per item, events from capture to storage, sort sent vs confirmed | History page |
| Bins | Previous level, average/peak, emptying count, hours between emptying, emptying history, labelled time-to-full estimate (only with ≥ 4 rising readings over ≥ 30 min) | Bins page |
| Reports | Date range, daily chart, Telegram-format summary, CSV per table, ZIP of all, Excel if openpyxl is installed | Reports page, `echobin_core/reports.py` |
| Website link | Copies every table from the simulator; old format still served for older dashboards; admin actions through `POST /api/admin/alert` with `ECHOBIN_ADMIN_API_KEY` | `sim_link.py`, `sim_server.py` |
| Host | Writes the shared database, stores one LEVEL row per bin per minute (or on change), records SORTED confirmations, `--save-clips` for the dataset | `echobin_host.py` |

## 4. Database changes (schema version 2)

Added columns (nullable or with defaults, so old code still works):
`detections.uid, source, probs, audio_ref, needs_review, review_status, review_note, sort_status`;
`bin_levels.uid, source`.

Added tables: `events, review_log, alerts, notifications, bin_state, collections, heartbeats`.

Added indexes: unique `detections(uid)` and `bin_levels(uid)` where not NULL (so a CSV row the
host already wrote is never imported twice), plus lookups for review status, events by
detection, alerts by bin/status and pending notifications.

**Migration**: automatic on the first connection (`PRAGMA user_version` 0/1 → 2). If the file
already has data, a full copy is written first: `echobin.db.backup-v1-<date_time>.db`. Nothing
is renamed or deleted. To roll back, stop the programs and put the backup in place of
`echobin.db`. Manual backup at any time: `python -c "from echobin_core.store import backup;
print(backup('echobin.db'))"`.

## 5. Configuration

| Variable | Default | Meaning |
|---|---|---|
| `ECHOBIN_ALERT_PERCENT` | 80 | Bin full |
| `ECHOBIN_CRITICAL_PERCENT` | 95 | Severity becomes CRITICAL |
| `ECHOBIN_EMPTIED_PERCENT` | 30 | Counts as emptied; re-arms the bin |
| `ECHOBIN_REMIND_MINUTES` | 30 | Reminder interval while full |
| `ECHOBIN_ACK_MINUTES` | 60 | Reminders pause after acknowledge / "I'm on it" |
| `ECHOBIN_CONF_MIN` | 0.40 | Below: reject bin |
| `ECHOBIN_REVIEW_CONFIDENCE` | 0.60 | Below: flagged for review |
| `ECHOBIN_MIN_VERIFIED` | 10 | Verified items before metrics are called reliable |
| `ECHOBIN_ESP32_TIMEOUT`, `_AUDIO_TIMEOUT`, `_SERVICE_TIMEOUT`, `_TELEGRAM_TIMEOUT` | 30, 10, 90, 120 s | Stale after 1x, Offline after 3x |
| `ECHOBIN_SORT_CONFIRM_SECONDS` | 15 | Wait for `SORTED` |
| `ECHOBIN_NOTIFY_MAX_AGE_MINUTES` | 60 | Pending messages older than this are not sent |
| `ECHOBIN_DAILY_REPORT_HOUR` | off | Daily Telegram report at this hour (0–23) |
| `ECHOBIN_ADMIN_API_KEY` | off | Same value on simulator and website enables alert actions from the website |
| `ECHOBIN_TELEGRAM_BOT_TOKEN`, `ECHOBIN_TELEGRAM_CHAT_ID` | — | Telegram (env vars or Render/Streamlit secrets only) |

The firmware keeps its own `FULL_ALERT_PERCENT = 80` and 75% re-arm for its `FULL` sensor
records; the alert lifecycle uses the values above.

## 6. Testing

```
python -m unittest discover tests            # shared services, host telemetry, pages (30)
python -m unittest discover dashboard/tests  # dashboard pages, sign-in, import (16)
python sim_demo/test_telegram_alerts.py      # real simulator + fake Telegram, end to end (7)
```

All 53 pass on Windows with Python 3.12 and Streamlit 1.68. No Telegram credentials are needed.
Also run by hand: the simulator (scripted mode) with the website dashboard pointed at it, every
admin page in light and dark mode, an alert acknowledged through the website → simulator path,
the History audit trail, Reports exports.

**Not verified**: real Telegram delivery, the TensorFlow/YAMNet model mode (packages not
installed on this laptop; scripted mode used), `echobin_host.py live` against a real ESP32, the
servos, VL53L0X sensors and TCA9548A, and the Render deployment of this version.

## 7. Remaining limitations

- Reviews saved on the website live in the website's copy of the data and are lost when the
  online simulator restarts (laptop mode keeps them).
- "Sort confirmed" means the ESP32 finished its servo sequence. No sensor checks that the item
  physically left the boards or reached the bin.
- Fill-rate estimates are linear and only shown with enough rising readings.
- One shared admin password; the name recorded with actions is typed by the admin.
- The verified dataset links to audio only when clips were saved (`live --save-clips`) or a
  simulator sample was used; retraining stays a manual notebook step.

## 8. Recommended next steps (by impact)

1. Add the Telegram token and chat id in Render's Environment and run one real alert end to end.
2. Decide how the system runs during the demo: laptop `echobin_host.py live` (always on while the
   laptop is on) or a non-sleeping Render instance; free Render sleeps.
3. Bring the ESP32 back up with the separate servo supply and run `live --dry-run`, then `live`;
   watch the System page for ESP32, audio and servo status.
4. Record clips with `--save-clips`, review them, export the verified dataset and retrain in the
   notebook with ESP32-microphone audio.
5. Set `ECHOBIN_ADMIN_API_KEY` on both sides if alerts should be managed from the website.
