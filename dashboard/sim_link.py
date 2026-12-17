"""
Live link from the dashboard to the 3Rhythm Simulator (sim_demo/sim_server.py).

The website dashboard cannot read files on a laptop, so it asks the simulator for its data
over HTTP (GET /api/dashboard_export) and copies only the NEW rows into its own echobin.db.
Works with the online simulator (https://echobin.onrender.com) and with the simulator on
your own laptop (http://127.0.0.1:8765).

All times are stored in Malaysia time (UTC+8), whatever time zone the simulator or the
dashboard server runs in. Nothing here ever makes up data: if the simulator cannot be
reached, the dashboard keeps the last data it received and tries again next refresh.
"""
import csv
import hashlib
import io
import json
import sqlite3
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
ALERTS_CSV = "telegram_alerts.csv"           # read by the Alerts page
SIM_ALERT_SOURCE = "Simulator alert (no Telegram message sent)"
BOT_ALERT_SOURCE = "Telegram bot (simulator)"

_lock = threading.Lock()
_last = {"at": 0.0, "status": None}
_changes = {"n": 0}          # goes up whenever sync() wrote something new


def now_myt():
    """Current Malaysia time as a naive datetime (the format the database uses)."""
    return datetime.now(MYT).replace(tzinfo=None)


def _read_state(folder):
    try:
        return json.loads((folder / STATE_FILE).read_text())
    except (OSError, ValueError):
        return {}


INCREMENTAL = ("detections", "events", "bin_levels", "review_log")
SNAPSHOT = ("alerts", "notifications", "collections", "bin_state", "heartbeats")
TIME_COLUMNS = {"ts", "reviewed_at", "opened_ts", "acknowledged_ts", "started_ts", "resolved_ts",
                "delivered_ts", "completed_ts", "prev_ts", "last_emptied_ts", "updated_ts"}


def _fetch(url, state):
    query = (f"det={state.get('det', 0)}&lvl={state.get('lvl', 0)}"
             f"&lvl_id={state.get('lvl_id', 0)}&want=tables"
             + "".join(f"&{t}_id={state.get(t + '_id', 0)}" for t in INCREMENTAL))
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
    """The Alerts page log.
    - Simulator started with --telegram: the bot's own log (real Sent / Failed).
    - Otherwise: FULL when a bin passes 80% and EMPTIED when it drops back to the re-arm
      level, marked as simulator alerts with NO Telegram message (delivered left empty)."""
    rows = []
    bot_log = data.get("telegram_log") or []
    if data.get("telegram") or bot_log or data.get("source") == "hardware":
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
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    w.writerow(["time", "kind", "bin", "percent", "delivered", "by", "source"])
    w.writerows(rows)
    text = buf.getvalue()
    target = folder / ALERTS_CSV
    try:
        if target.read_text(encoding="utf-8") == text:
            return                              # unchanged: keep the file (and its cache) as is
    except OSError:
        pass
    tmp = folder / (ALERTS_CSV + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        f.write(text)
    tmp.replace(target)


def _digest(block):
    return hashlib.sha1(json.dumps(block, sort_keys=True, default=str).encode()).hexdigest()


def _copy_tables(conn, tables, shift, seen=None):
    """New simulators send every table of the shared database. Incremental tables keep the
    simulator's ids (INSERT OR IGNORE, so a review saved here is never overwritten); the
    small snapshot tables are replaced, but only when they changed (`seen`: table -> digest
    of the last copy, updated here), so a refresh that brings nothing new writes nothing and
    the dashboard's query cache stays valid. Times move to Malaysia time like everything else.
    Returns (last ids of the incremental tables, number of tables written)."""
    last, written = {}, 0
    seen = {} if seen is None else seen
    for name in INCREMENTAL + SNAPSHOT:
        block = tables.get(name)
        if not block:
            continue
        if name in SNAPSHOT:
            digest = _digest(block)
            if seen.get(name) == digest:
                continue
            seen[name] = digest
        elif not block["rows"]:
            continue
        written += 1
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({name})")}
        cols = [c for c in block["columns"] if c in have]
        idx = [block["columns"].index(c) for c in cols]
        rows = []
        for raw in block["rows"]:
            row = [raw[i] for i in idx]
            for j, c in enumerate(cols):
                if c in TIME_COLUMNS and isinstance(row[j], str) and row[j]:
                    try:
                        row[j] = _shift(row[j], shift)
                    except ValueError:
                        pass
            rows.append(row)
        if name in SNAPSHOT:
            conn.execute(f"DELETE FROM {name}")
        marks = ",".join("?" * len(cols))
        conn.executemany(f"INSERT OR IGNORE INTO {name}({', '.join(cols)}) VALUES({marks})", rows)
        if name in INCREMENTAL and block["rows"] and "id" in block["columns"]:
            last[name] = block["rows"][-1][block["columns"].index("id")]
    return last, written


def admin_action(url, alert_id, action, by):
    """Acknowledge, start emptying or resolve an alert on the simulator, which owns the
    alert and its Telegram bot. Needs ECHOBIN_ADMIN_API_KEY set on both sides.
    Returns (ok, message)."""
    import os
    key = os.environ.get("ECHOBIN_ADMIN_API_KEY", "").strip()
    if not key:
        return False, ("Alert actions on the website need ECHOBIN_ADMIN_API_KEY in the app's "
                       "secrets and on the simulator.")
    body = json.dumps({"alert_id": int(alert_id), "action": action, "by": by,
                       "key": key}).encode()
    req = urllib.request.Request(f"{url.rstrip('/')}/api/admin/alert", data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "echobin-dashboard"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            reply = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            reply = json.loads(exc.read().decode("utf-8"))
        except ValueError:
            reply = {"ok": False, "error": f"HTTP {exc.code}"}
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return False, f"The simulator could not be reached ({type(exc).__name__})."
    with _lock:
        _last["at"] = 0.0                       # show the change at the next refresh
    return bool(reply.get("ok")), reply.get("message") or reply.get("error") or ""


def _describe(exc, kind="simulation"):
    if kind == "hardware":
        if isinstance(exc, (urllib.error.URLError, OSError, json.JSONDecodeError)):
            return ("offline", "The hardware laptop cannot be reached. It must be on, online and "
                               "sharing its data.")
        return ("error", f"Unexpected answer from the hardware laptop ({type(exc).__name__}).")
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


def _forget(folder):
    """Delete the dashboard's copy of the data, to start again from scratch."""
    for name in ("echobin.db", "echobin.db-wal", "echobin.db-shm", ALERTS_CSV, STATE_FILE):
        (folder / name).unlink(missing_ok=True)


def sync(url, folder):
    """Copy new simulator rows into folder/echobin.db. Returns a status dict for the page.
    Safe to call on every page run: it asks the simulator at most every few seconds."""
    folder = Path(folder)
    with _lock:
        if _last["status"] and time.time() - _last["at"] < MIN_SECONDS_BETWEEN_CALLS:
            return _last["status"]
        folder.mkdir(parents=True, exist_ok=True)
        state = _read_state(folder)
        # Another address is another data source: never show its rows under the new name.
        address = hashlib.sha256(url.encode()).hexdigest()[:16]
        if state and state.get("address") != address:
            _forget(folder)
            state = {}
        # Before the first answer only the address tells them apart: the real hardware is
        # shared from a laptop through a Cloudflare tunnel.
        kind = state.get("kind") or ("hardware" if ".trycloudflare.com" in url else "simulation")
        status = {"url": url, "kind": kind, "ok": False, "state": "", "message": "",
                  "new_drops": 0, "new_levels": 0,
                  "sim_time": state.get("sim_time", ""),         # Malaysia time, last success
                  "fetched_epoch": state.get("last_ok_epoch"),   # our clock, last success
                  "changes": _changes["n"],
                  "telegram": state.get("telegram", False)}
        try:
            data = _fetch(url, state)
            kind = ("simulation" if data.get("simulated") else
                    "hardware" if data.get("source") == "hardware" else None)
            if not kind:
                raise ValueError("the server did not say where its data comes from")
            status["kind"] = kind
            if data.get("session") != state.get("session"):
                # New simulator run (fresh data or the online server restarted):
                # start the dashboard's copy from scratch so nothing is counted twice.
                _forget(folder)
                state = {"session": data.get("session")}
                data = _fetch(url, state)
            shift = _to_myt_shift(data)
            tables = data.get("tables")
            conn = db.connect(folder / "echobin.db")
            try:
                if tables:                              # simulator with the shared services
                    seen = dict(state.get("snapshots") or {})
                    with conn:
                        last, written = _copy_tables(conn, tables, shift, seen)
                    state.update({f"{t}_id": i for t, i in last.items()})
                    state["snapshots"] = seen           # saved only after the commit
                    if written:
                        _changes["n"] += 1
                    det = tables.get("detections", {}).get("rows", [])
                    lvl = tables.get("bin_levels", {}).get("rows", [])
                else:                                   # older simulator: the CSV rows
                    det = [r for r in (_clean_detection(x, shift) for x in data["detections"]) if r]
                    lvl_rows = [x[1:] for x in data["levels_db"]] + data["levels_csv"]
                    lvl = sorted((r for r in (_clean_level(x, shift) for x in lvl_rows) if r),
                                 key=lambda r: r[0])
                    if det or lvl:
                        _changes["n"] += 1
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
            state["kind"], state["address"] = kind, address
            state["telegram"] = bool(data.get("telegram"))
            state["admin_actions"] = bool(data.get("admin_actions"))
            state["shared_services"] = bool(tables)
            state["last_ok_epoch"] = time.time()
            (folder / STATE_FILE).write_text(json.dumps(state))
            status.update(ok=True, state="live", new_drops=len(det), new_levels=len(lvl),
                          fetched_epoch=state["last_ok_epoch"], changes=_changes["n"],
                          sim_time=state["sim_time"], telegram=state["telegram"],
                          admin_actions=state["admin_actions"],
                          shared_services=state["shared_services"])
        except sqlite3.Error as exc:
            status["state"] = "error"
            status["message"] = f"The dashboard's copy of the data could not be updated ({exc})."
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as exc:
            status["state"], status["message"] = _describe(exc, status["kind"])
        _last.update(at=time.time(), status=status)
        return status
