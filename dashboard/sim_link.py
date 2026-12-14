"""
Live link from the dashboard to the EchoBin simulator (sim_demo/sim_server.py).

The website dashboard cannot read files on a laptop, so it asks the simulator for its data
over HTTP (GET /api/dashboard_export) and copies only the NEW rows into its own echobin.db.
Works with the online simulator (https://echobin.onrender.com) and with the simulator on
your own laptop (http://127.0.0.1:8765).

All times are stored in Malaysia time (UTC+8), whatever time zone the simulator or the
dashboard server runs in. Nothing here ever makes up data: if the simulator cannot be
reached, the dashboard keeps the last data it received and tries again next refresh.
"""
import csv
import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import echobin_db as db

MYT = timezone(timedelta(hours=8), "MYT")   # Malaysia has no daylight saving time
MIN_SECONDS_BETWEEN_CALLS = 2                # many visitors -> at most one request every 2 s
TIMEOUT_SECONDS = 15                         # the free online server needs ~1 min to wake up
STATE_FILE = "sim_link_state.json"
ALERTS_CSV = "telegram_alerts.csv"           # read by the Bin alerts page
SIM_ALERT_SOURCE = "Simulator alert (no Telegram message sent)"
BOT_ALERT_SOURCE = "Telegram bot (simulator)"

_lock = threading.Lock()
_last = {"at": 0.0, "status": None}


def now_myt():
    """Current Malaysia time as a naive datetime (the format the database uses)."""
    return datetime.now(MYT).replace(tzinfo=None)


def _read_state(folder):
    try:
        return json.loads((folder / STATE_FILE).read_text())
    except (OSError, ValueError):
        return {}


def _fetch(url, state):
    query = (f"det={state.get('det', 0)}&lvl={state.get('lvl', 0)}"
             f"&lvl_id={state.get('lvl_id', 0)}")
    req = urllib.request.Request(f"{url.rstrip('/')}/api/dashboard_export?{query}",
                                 headers={"User-Agent": "echobin-dashboard"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _to_myt_shift(data):
    """How much to add to the simulator's local timestamps to get Malaysia time."""
    offset = data.get("server_utc_offset")
    if isinstance(offset, (int, float)):
        return timedelta(hours=8) - timedelta(seconds=offset)
    # Older simulator without clock info: compare its clock with ours in whole quarter hours.
    try:
        server = datetime.strptime(data.get("server_time"), db.TS_FORMAT)
    except (TypeError, ValueError):
        return timedelta(0)
    quarters = round((now_myt() - server).total_seconds() / 900)
    return timedelta(minutes=15 * quarters)


def _shift(ts, shift):
    return (datetime.strptime(ts.strip(), db.TS_FORMAT) + shift).strftime(db.TS_FORMAT)


def _clean_detection(row, shift):
    if len(row) != 4:
        return None
    try:
        return _shift(row[0], shift), row[1].strip().lower(), float(row[2]), row[3].strip().lower()
    except ValueError:
        return None


def _clean_level(row, shift):
    if len(row) != 5:
        return None
    ts, kind, bin_name, pct, mm = (str(c).strip() for c in row)
    try:
        return _shift(ts, shift), kind, bin_name.lower(), int(float(pct)), int(float(mm))
    except ValueError:
        return None


def _write_alert_log(conn, folder, data, shift):
    """The Bin alerts page log.
    - Simulator started with --telegram: the bot's own log (real Sent / Failed).
    - Otherwise: FULL when a bin passes 80% and EMPTIED when it drops back to the re-arm
      level, marked as simulator alerts with NO Telegram message (delivered left empty)."""
    rows = []
    bot_log = data.get("telegram_log") or []
    if data.get("telegram") or bot_log:
        for r in bot_log:
            if len(r) < 5:
                continue
            try:
                rows.append([_shift(r[0], shift), r[1], r[2], r[3], r[4],
                             r[5] if len(r) > 5 else "", BOT_ALERT_SOURCE])
            except ValueError:
                continue
    else:
        full_reset = int(data.get("full_reset", 75))
        waiting = {}
        for ts, kind, bin_name, pct in conn.execute(
                "SELECT ts, kind, bin, percent FROM bin_levels ORDER BY ts, id"):
            if kind == "FULL":
                waiting[bin_name] = True
                rows.append([ts, "FULL", bin_name, pct, "", "", SIM_ALERT_SOURCE])
            elif waiting.get(bin_name) and pct <= full_reset:
                waiting[bin_name] = False
                rows.append([ts, "EMPTIED", bin_name, pct, "", "", SIM_ALERT_SOURCE])
    tmp = folder / (ALERTS_CSV + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["time", "kind", "bin", "percent", "delivered", "by", "source"])
        w.writerows(rows)
    tmp.replace(folder / ALERTS_CSV)


def _describe(exc):
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 404:
            return ("not_ready", "The simulator is online but has no dashboard link yet "
                                 "(it needs the latest simulator code deployed).")
        if exc.code in (502, 503, 504):
            return ("waking", "The simulator is waking up.")
        return ("error", f"The simulator answered with HTTP {exc.code}.")
    if isinstance(exc, (TimeoutError, urllib.error.URLError, OSError, json.JSONDecodeError)):
        return ("waking", "Waking up the simulator...")
    return ("error", f"Unexpected answer from the simulator ({type(exc).__name__}).")


def sync(url, folder):
    """Copy new simulator rows into folder/echobin.db. Returns a status dict for the page.
    Safe to call on every page run: it asks the simulator at most every few seconds."""
    folder = Path(folder)
    with _lock:
        if _last["status"] and time.time() - _last["at"] < MIN_SECONDS_BETWEEN_CALLS:
            return _last["status"]
        folder.mkdir(parents=True, exist_ok=True)
        state = _read_state(folder)
        status = {"url": url, "ok": False, "state": "", "message": "",
                  "new_drops": 0, "new_levels": 0,
                  "sim_time": state.get("sim_time", ""),         # Malaysia time, last success
                  "telegram": state.get("telegram", False)}
        try:
            data = _fetch(url, state)
            if not data.get("simulated"):
                raise ValueError("the server did not mark its data as simulated")
            if data.get("session") != state.get("session"):
                # New simulator run (fresh data or the online server restarted):
                # start the dashboard's copy from scratch so nothing is counted twice.
                (folder / "echobin.db").unlink(missing_ok=True)
                state = {"session": data.get("session")}
                data = _fetch(url, state)
            shift = _to_myt_shift(data)
            det = [r for r in (_clean_detection(x, shift) for x in data["detections"]) if r]
            lvl_rows = [x[1:] for x in data["levels_db"]] + data["levels_csv"]
            lvl = sorted((r for r in (_clean_level(x, shift) for x in lvl_rows) if r),
                         key=lambda r: r[0])
            conn = db.connect(folder / "echobin.db")
            try:
                with conn:
                    conn.executemany("INSERT INTO detections(ts, predicted, confidence, "
                                     "sent_to_bin) VALUES(?,?,?,?)", det)
                    conn.executemany("INSERT INTO bin_levels(ts, kind, bin, percent, "
                                     "distance_mm) VALUES(?,?,?,?,?)", lvl)
                _write_alert_log(conn, folder, data, shift)
            finally:
                conn.close()
            state["det"] = state.get("det", 0) + len(data["detections"])
            state["lvl"] = state.get("lvl", 0) + len(data["levels_csv"])
            if data["levels_db"]:
                state["lvl_id"] = data["levels_db"][-1][0]
            state["sim_time"] = _shift(data["server_time"], shift)
            state["telegram"] = bool(data.get("telegram"))
            (folder / STATE_FILE).write_text(json.dumps(state))
            status.update(ok=True, state="live", new_drops=len(det), new_levels=len(lvl),
                          sim_time=state["sim_time"], telegram=state["telegram"])
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as exc:
            status["state"], status["message"] = _describe(exc)
        _last.update(at=time.time(), status=status)
        return status
