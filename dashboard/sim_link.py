"""
Live link from the dashboard to the EchoBin SIMULATION server (sim_demo/sim_server.py).

The website dashboard cannot read files on a laptop, so it asks the simulation server
for its data over HTTP (GET /api/dashboard_export) and copies the new rows into its own
echobin.db. Works with the online simulation (https://echobin.onrender.com) and with the
simulation on your own laptop (http://127.0.0.1:8765) when the dashboard runs there too.

Everything this module stores is SIMULATED data. It never touches real sorter data.
"""
import csv
import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import echobin_db as db

MIN_SECONDS_BETWEEN_CALLS = 3          # many visitors -> at most one request every 3 s
TIMEOUT_SECONDS = 12                   # the free online server needs ~30-60 s to wake up
STATE_FILE = "sim_link_state.json"
ALERTS_CSV = "telegram_alerts.csv"     # read by the Alerts page

_lock = threading.Lock()
_last = {"at": 0.0, "status": None}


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


def _clock_shift(server_time):
    """The simulation writes its own local time. If it runs in another time zone than
    the dashboard (e.g. Render in UTC, laptop in UTC+8), shift by whole quarter hours."""
    try:
        server = datetime.strptime(server_time, db.TS_FORMAT)
    except (TypeError, ValueError):
        return timedelta(0)
    quarters = round((datetime.now() - server).total_seconds() / 900)
    return timedelta(minutes=15 * quarters)


def _shift(ts, shift):
    if not shift:
        return ts
    return (datetime.strptime(ts, db.TS_FORMAT) + shift).strftime(db.TS_FORMAT)


def _clean_detection(row, shift):
    if len(row) != 4:
        return None
    try:
        ts = _shift(row[0].strip(), shift)
        return ts, row[1].strip().lower(), float(row[2]), row[3].strip().lower()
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


def _write_alert_log(conn, folder, full_reset):
    """Rebuild the Alerts page log from the simulated levels: a FULL alert, then
    EMPTIED once that bin drops back to the re-arm level (as the firmware does)."""
    rows, waiting = [], {}
    for ts, kind, bin_name, pct in conn.execute(
            "SELECT ts, kind, bin, percent FROM bin_levels ORDER BY ts, id"):
        if kind == "FULL":
            waiting[bin_name] = True
            rows.append([ts, "FULL", bin_name, pct, 1, ""])
        elif waiting.get(bin_name) and pct <= full_reset:
            waiting[bin_name] = False
            rows.append([ts, "EMPTIED", bin_name, pct, 1, "simulation"])
    tmp = folder / (ALERTS_CSV + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["time", "kind", "bin", "percent", "delivered", "by"])
        w.writerows(rows)
    tmp.replace(folder / ALERTS_CSV)


def sync(url, folder):
    """Copy new simulated rows into folder/echobin.db. Returns a status dict for the page.
    Safe to call on every page run: it only asks the server every few seconds."""
    folder = Path(folder)
    with _lock:
        if _last["status"] and time.time() - _last["at"] < MIN_SECONDS_BETWEEN_CALLS:
            return _last["status"]
        folder.mkdir(parents=True, exist_ok=True)
        state = _read_state(folder)
        status = {"url": url, "ok": False, "error": "", "new_drops": 0, "new_levels": 0,
                  "last_ok": state.get("last_ok", ""), "mode": state.get("mode", "")}
        try:
            data = _fetch(url, state)
            if not data.get("simulated"):
                raise ValueError("the server did not mark its data as simulated")
            if data.get("session") != state.get("session"):
                # New simulation run (fresh data or the online server restarted):
                # start the dashboard's simulated history from scratch.
                (folder / "echobin.db").unlink(missing_ok=True)
                state = {"session": data.get("session")}
                data = _fetch(url, state)
            shift = _clock_shift(data.get("server_time"))
            det = [r for r in (_clean_detection(x, shift) for x in data["detections"]) if r]
            lvl_rows = [x[1:] for x in data["levels_db"]] + data["levels_csv"]
            lvl = [r for r in (_clean_level(x, shift) for x in lvl_rows) if r]
            lvl.sort(key=lambda r: r[0])
            conn = db.connect(folder / "echobin.db")
            try:
                with conn:
                    conn.executemany("INSERT INTO detections(ts, predicted, confidence, "
                                     "sent_to_bin) VALUES(?,?,?,?)", det)
                    conn.executemany("INSERT INTO bin_levels(ts, kind, bin, percent, "
                                     "distance_mm) VALUES(?,?,?,?,?)", lvl)
                _write_alert_log(conn, folder, int(data.get("full_reset", 75)))
            finally:
                conn.close()
            state["det"] = state.get("det", 0) + len(data["detections"])
            state["lvl"] = state.get("lvl", 0) + len(data["levels_csv"])
            if data["levels_db"]:
                state["lvl_id"] = data["levels_db"][-1][0]
            state["last_ok"] = datetime.now().strftime(db.TS_FORMAT)
            state["mode"] = data.get("mode", "")
            (folder / STATE_FILE).write_text(json.dumps(state))
            status.update(ok=True, new_drops=len(det), new_levels=len(lvl),
                          last_ok=state["last_ok"], mode=state["mode"],
                          telegram=bool(data.get("telegram")))
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as exc:
            reason = getattr(exc, "reason", None) or exc
            status["error"] = f"{type(exc).__name__}: {reason}"
        _last.update(at=time.time(), status=status)
        return status
