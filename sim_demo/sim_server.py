#!/usr/bin/env python3
"""
3Rhythm SIMULATION server (for the recorded demo video).

Runs on the laptop. Nothing here talks to the ESP32 and nothing in the
production folders is changed.

  * serves the browser animation (index.html) at http://127.0.0.1:8765
  * classifies recorded WAV files from sim_demo/samples/ with model_v2.joblib
    (same features as `echobin_host.py live`)
  * writes SIMULATED_DATA/detections.csv and SIMULATED_DATA/bin_levels.csv in
    the same format echobin_host.py writes, so the existing Streamlit
    dashboard can show them (ECHOBIN_DATA_DIR=sim_demo/SIMULATED_DATA)
  * bin fill levels come from sliders on the page, not from real sensors

Run from the 3Rhythm folder:
  python sim_demo/sim_server.py               # real model if installed
  python sim_demo/sim_server.py --scripted    # no AI, label = sample folder
  python sim_demo/sim_server.py --fresh       # start with empty demo data
  python sim_demo/sim_server.py --telegram    # also send real Telegram alerts
                                              # (also on when ECHOBIN_TELEGRAM_BOT_TOKEN and
                                              # ECHOBIN_TELEGRAM_CHAT_ID are both set, so the
                                              # online simulator can send them; see telegram_wanted)
  python sim_demo/sim_server.py --wokwi       # also send each result to the Wokwi sketch
                                              # (simulation/wokwi_echobin_mqtt) over public MQTT
  python sim_demo/sim_server.py --public      # ONLINE mode, for hosting at a public URL
                                              # (see "Run it online" in sim_demo/README.md)

--public (or ECHOBIN_PUBLIC=1) listens on all network interfaces (0.0.0.0) and the
PORT the host gives, opens no browser, does not keep visitors' microphone recordings,
and turns the "Teach the model" panel off (a visitor would change the model for
everybody) unless ECHOBIN_ALLOW_TEACH=1. Wokwi stays off unless --wokwi is passed.
Telegram is on when its two settings are set on the host (or --telegram is passed).
Everything a drop does is the same as on the laptop.

"Teach the model" (page panel 6): record labelled live-mic drops into
sim_demo/training_live/<material>/, press Retrain, and a NEW model is saved in
sim_demo/models/. model_v2.joblib is never changed. The model you pick on the
page is remembered in sim_demo/models/active_model.txt.
"""
import argparse
import csv
import json
import os
import shutil
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SAMPLES = HERE / "samples"
DATA_DIR = HERE / "SIMULATED_DATA"
DET_CSV = DATA_DIR / "detections.csv"
LEV_CSV = DATA_DIR / "bin_levels.csv"
LIVE_DIR = HERE / "live_recordings"     # real drops recorded with the laptop mic

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
from sim_classifier import CONF_MIN, load_classifier, to_bin  # noqa: E402
import sim_trainer  # noqa: E402
from echobin_core import health, services  # noqa: E402  shared with echobin_host.py
from echobin_core.config import settings  # noqa: E402
from echobin_core.store import Store  # noqa: E402

ORIGINAL_MODEL = ROOT / "model_v2.joblib"
ACTIVE_FILE = sim_trainer.MODELS_DIR / "active_model.txt"


def model_path_for(name):
    """Only model_v2.joblib or a file inside sim_demo/models/ may be loaded."""
    if name == ORIGINAL_MODEL.name:
        return ORIGINAL_MODEL
    p = (sim_trainer.MODELS_DIR / name).resolve()
    if p.parent == sim_trainer.MODELS_DIR.resolve() and p.suffix == ".joblib" and p.is_file():
        return p
    return None

BINS = ["glass", "metal", "plastic", "paper", "reject"]   # left to right, as built
FULL_ALERT_PERCENT = settings.alert_percent   # 80, same as firmware
FULL_ALERT_RESET_PERCENT = 75    # same as firmware: when the ESP32 sends another FULL record
# (the alert lifecycle and Telegram use settings.emptied_percent, 30%: echobin_core/alerts.py)
SIM_EMPTY_MM, SIM_FULL_MM = 300, 50   # pretend sensor distances, for the CSV only
TS = "%Y-%m-%d %H:%M:%S"

# Wokwi bridge (SIMULATION ONLY). Must match MQTT_TOPIC in the Wokwi sketch.
MQTT_HOST, MQTT_PORT = "broker.hivemq.com", 1883
MQTT_TOPIC = "echobin/sim-19ec5b/cmd"

# Everything a drop or a slider does goes through the shared services (echobin_core), into
# SIMULATED_DATA/echobin.db: the same code path as echobin_host.py with the real ESP32.
DB_PATH = DATA_DIR / "echobin.db"


def store():
    return state["store"]


def engine():
    return state["notifier"].engine


def record_level(bin_name, pct, kind="LEVEL", write_row=True):
    """Store a simulated reading and evaluate its alert. Returns (kind, alert_id) or None."""
    mm = int(SIM_EMPTY_MM - (SIM_EMPTY_MM - SIM_FULL_MM) * pct / 100)
    try:
        decision = services.record_level(store(), bin_name, pct, mm, engine=engine(), kind=kind,
                                         source="simulator", write_row=write_row)
    except Exception as exc:
        services.report_error(store(), "database", f"Simulated reading not stored ({exc})")
        return None
    if decision:
        state["notifier"].wake()
    return decision


def level_heartbeat():
    """Simulator heartbeat every 30 s. Like the firmware's periodic reports, every known
    level is stored again once a minute, so unchanged bins don't look silent on the
    dashboard; each repeat also lets the alert engine send reminders."""
    tick = 0
    while True:
        time.sleep(30)
        tick += 1
        try:
            services.heartbeat(store(), "simulator", "ok",
                               f"Running ({state['classifier'].mode} mode)")
        except Exception as exc:
            print(f"[SIM] heartbeat not stored ({type(exc).__name__}: {exc})")
        if tick % 2:
            continue
        with lock:
            current = dict(state["last_pct"])
        for b, pct in current.items():
            record_level(b, pct)


lock = threading.Lock()
state = {"last_pct": {}, "classifier": None, "reason": "", "alert_armed": {b: True for b in BINS},
         "telegram": False, "store": None, "notifier": None, "wokwi": False, "topic": MQTT_TOPIC, "mqtt_host": MQTT_HOST,
         "public": False, "teach": True, "dashboard_url": "http://localhost:8501"}
MAX_UPLOAD = 10_000_000          # bytes; a 1.4 s live-mic WAV is about 0.13 MB


def env_on(name):
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


# ------------------------------------------------------------ MQTT (stdlib)
def _mqtt_str(text):
    b = text.encode("utf-8")
    return len(b).to_bytes(2, "big") + b


def _mqtt_packet(kind, body):
    n, length = len(body), b""
    while True:                                   # MQTT "remaining length" varint
        digit, n = n % 128, n // 128
        length += bytes([digit | (0x80 if n else 0)])
        if not n:
            break
    return bytes([kind]) + length + body


def mqtt_publish(host, port, topic, payload, timeout=4.0):
    """Publish one QoS 0 message with MQTT 3.1.1 and disconnect. No extra packages."""
    client_id = f"echobin-sim-{int(time.time() * 1000) % 10**8}"
    connect = _mqtt_str("MQTT") + bytes([4, 0x02, 0, 30]) + _mqtt_str(client_id)
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.sendall(_mqtt_packet(0x10, connect))
        ack = s.recv(4)
        if len(ack) < 4 or ack[0] != 0x20 or ack[3] != 0:
            raise ConnectionError(f"broker refused connection ({ack.hex()})")
        s.sendall(_mqtt_packet(0x30, _mqtt_str(topic) + payload.encode("utf-8")))
        s.sendall(b"\xe0\x00")                    # DISCONNECT


def send_to_wokwi(result):
    """Sends the same CLASSIFY line you would type into the Wokwi Serial Monitor."""
    line = f"CLASSIFY {result['predicted']} {result['confidence']:.2f}"
    if result["mode"] != "model":
        line += " SCRIPTED"
    last_exc = None
    for attempt in range(3):                      # the public broker is sometimes slow to answer
        try:
            mqtt_publish(state["mqtt_host"], MQTT_PORT, state["topic"], line, timeout=10.0)
            print(f"[SIM] -> Wokwi ({state['topic']}): {line}")
            return {"sent": True, "line": line}
        except OSError as exc:
            last_exc = exc
            print(f"[SIM] MQTT attempt {attempt + 1} failed: {exc}")
            time.sleep(0.5)
    print(f"[SIM] Could not reach MQTT broker {state['mqtt_host']}:{MQTT_PORT}: {last_exc}")
    return {"sent": False, "line": line, "error": str(last_exc)}


EXPORT_MAX_ROWS = 20000          # per list, so one request stays small


def session_id():
    """Changes whenever SIMULATED_DATA starts empty (--fresh, or a new online server),
    so a website dashboard knows to throw away the old simulated history."""
    f = DATA_DIR / "session_id.txt"
    if not f.exists():
        DATA_DIR.mkdir(exist_ok=True)
        f.write_text(time.strftime("%Y%m%d%H%M%S") + f"-{os.getpid()}")
    return f.read_text().strip()


def _csv_rows(path, skip):
    if not path.exists():
        return 0, []
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        rows = list(csv.reader(f))[1:]               # first line is the header
    return len(rows), rows[skip:skip + EXPORT_MAX_ROWS]


EXPORT_TABLES = {          # table -> (id column for incremental copy or None for a snapshot)
    "detections": "id", "events": "id", "bin_levels": "id", "review_log": "id",
    "alerts": None, "notifications": None, "collections": None, "bin_state": None,
    "heartbeats": None,
}
SNAPSHOT_ROWS = 2000       # newest rows of each snapshot table


def _tables(conn, num):
    out = {}
    for table, key in EXPORT_TABLES.items():
        if key:
            cur = conn.execute(f"SELECT * FROM {table} WHERE id > ? ORDER BY id LIMIT ?",
                               (num(f"{table}_id"), EXPORT_MAX_ROWS))
        else:
            order = "ORDER BY rowid DESC" if table != "heartbeats" else ""
            cur = conn.execute(f"SELECT * FROM {table} {order} LIMIT {SNAPSHOT_ROWS}")
        out[table] = {"columns": [d[0] for d in cur.description],
                      "rows": [list(r) for r in cur.fetchall()]}
    return out


def dashboard_export(query):
    """Read-only copy of the SIMULATED data for a dashboard that runs somewhere else
    (for example the Streamlit website).

    New dashboards read "tables": every table of the shared database, copied incrementally
    (?detections_id=<last id>&events_id=...) or as a snapshot (alerts, notifications...).
    The older keys (detections, levels_csv, levels_db, telegram_log) stay, in their old
    format, so a dashboard that was not updated yet keeps working."""
    from urllib.parse import parse_qs

    def num(name):
        try:
            return max(0, int(parse_qs(query).get(name, ["0"])[0]))
        except ValueError:
            return 0

    with lock:
        det_total, det = _csv_rows(DET_CSV, num("det"))
        lvl_total, lvl = _csv_rows(LEV_CSV, num("lvl"))
        lvl_db, last_id, tables = [], num("lvl_id"), {}
        if DB_PATH.exists():
            import sqlite3
            conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=5)
            try:
                lvl_db = conn.execute(
                    "SELECT id, ts, kind, bin, percent, distance_mm FROM bin_levels "
                    "WHERE id > ? ORDER BY id LIMIT ?", (last_id, EXPORT_MAX_ROWS)).fetchall()
                if "tables" in parse_qs(query).get("want", []):
                    tables = _tables(conn, num)
            except sqlite3.Error as exc:
                print(f"[SIM] export could not read the database ({exc})")
                lvl_db = []
            finally:
                conn.close()
    tg_log = []
    if TELEGRAM_LOG.exists():
        with open(TELEGRAM_LOG, newline="", encoding="utf-8", errors="replace") as f:
            tg_log = list(csv.reader(f))[1:][-EXPORT_MAX_ROWS:]
    now = time.time()
    out = {"simulated": True, "session": session_id(), "server_time": time.strftime(TS),
           "server_epoch": round(now, 3),
           "server_utc_offset": time.localtime(now).tm_gmtoff,   # seconds east of UTC
           "telegram_log": tg_log,
           "mode": state["classifier"].mode, "telegram": state["telegram"],
           "full_alert": FULL_ALERT_PERCENT, "full_reset": FULL_ALERT_RESET_PERCENT,
           "emptied_percent": settings.emptied_percent,
           "conf_min": CONF_MIN, "review_confidence": settings.review_confidence,
           "admin_actions": bool(admin_key()),
           # old format: four / five columns, without the detection id
           "detections": [r[:4] for r in det], "detections_total": det_total,
           "levels_csv": [r[:5] for r in lvl], "levels_csv_total": lvl_total,
           "levels_db": [list(r) for r in lvl_db]}
    if tables:
        out["tables"] = tables
    return out


LIVE_ALERTS, LIVE_ROWS = 8, 6      # newest rows per list in /api/live (kept small: polled every 3 s)


def _dicts(sql, params=()):
    with store().tx() as conn:          # one short read under the store's lock
        cur = conn.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


def live_snapshot():
    """GET /api/live: what the simulator page shows as LIVE, read from the shared database.
    READ-ONLY and cheap (a few small queries), so the page can ask every 3 s. Whatever changed
    it - a slider on another page, a worker's "I'm on it" in Telegram, the dashboard's alert
    buttons, an emptied bin - shows up here. Nothing is decided or sent from here."""
    levels = {r["bin"]: {"percent": r["percent"], "ts": r["ts"], "epoch": r["epoch"]}
              for r in _dicts("SELECT bin, percent, ts, epoch FROM bin_state")}
    alerts = _dicts(
        "SELECT id, bin, status, severity, opened_ts, last_percent, peak_percent, "
        "acknowledged_ts, acknowledged_by, started_ts, worker, resolved_ts, resolved_by, "
        "reminders FROM alerts ORDER BY (status = 'resolved'), id DESC LIMIT ?", (LIVE_ALERTS,))
    notes = _dicts("SELECT id, ts, alert_id, kind, bin, percent, by_user, status, body "
                   "FROM notifications WHERE kind != 'REPORT' ORDER BY id DESC LIMIT ?", (LIVE_ROWS,))
    emptied = _dicts("SELECT id, bin, completed_ts, worker, percent_before, percent_after, method "
                     "FROM collections ORDER BY id DESC LIMIT ?", (LIVE_ROWS,))
    drops = _dicts("SELECT id, uid, ts, predicted, confidence, sent_to_bin, sort_status, source "
                   "FROM detections ORDER BY id DESC LIMIT ?", (LIVE_ROWS,))
    counts = _dicts("SELECT COUNT(*) AS drops, COALESCE(SUM(sent_to_bin = 'reject'), 0) AS rejects, "
                    "(SELECT COUNT(*) FROM alerts) AS alerts, "
                    "(SELECT COUNT(*) FROM alerts WHERE status != 'resolved') AS open_alerts "
                    "FROM detections")[0]
    now = time.time()
    return {"ok": True, "simulated": True, "server_time": time.strftime(TS),
            "server_epoch": round(now, 3), "session": session_id(),
            "telegram": state["telegram"], "full_alert": FULL_ALERT_PERCENT,
            "emptied_percent": settings.emptied_percent,
            "levels": levels, "alerts": alerts, "notifications": notes,
            "collections": emptied, "detections": drops, "counts": counts,
            "health": health.overview(store_heartbeats(), now=now, mode="simulator")}


def store_heartbeats():
    cols = ["component", "state", "detail", "error", "last_seen_epoch", "last_ok_epoch",
            "last_error_epoch", "updated_ts"]
    return [dict(zip(cols, r)) for r in store().read(f"SELECT {', '.join(cols)} FROM heartbeats")]


def admin_key():
    return os.environ.get("ECHOBIN_ADMIN_API_KEY", "").strip()


def admin_alert_action(body):
    """POST /api/admin/alert from the dashboard: acknowledge, start emptying or resolve an
    alert. Needs ECHOBIN_ADMIN_API_KEY on both sides; without it the endpoint is closed."""
    import hmac
    key = admin_key()
    if not key:
        return 403, {"ok": False, "error": "Alert actions are turned off on this simulator "
                                           "(ECHOBIN_ADMIN_API_KEY is not set)."}
    if not hmac.compare_digest(str(body.get("key", "")).encode(), key.encode()):
        time.sleep(1)
        return 403, {"ok": False, "error": "Wrong admin key."}
    action, by = body.get("action"), str(body.get("by", ""))[:60]
    try:
        alert_id = int(body.get("alert_id"))
    except (TypeError, ValueError):
        return 400, {"ok": False, "error": "alert_id must be a number"}
    do = {"acknowledge": engine().acknowledge, "start": engine().start_emptying,
          "resolve": engine().resolve}.get(action)
    if do is None:
        return 400, {"ok": False, "error": "action must be acknowledge, start or resolve"}
    ok, message = do(alert_id, by)
    state["notifier"].wake()
    return 200, {"ok": ok, "message": message}


def append_row(path, header, row):
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(header)
        w.writerow(row)


def list_samples():
    out = []
    for p in sorted(SAMPLES.rglob("*")):
        if p.suffix.lower() == ".wav" and p.is_file():
            rel = p.relative_to(SAMPLES).as_posix()
            folder = p.parent.name if p.parent != SAMPLES else ""
            out.append({"name": rel, "folder_label": folder})
    return out


def safe_sample(name):
    p = (SAMPLES / name).resolve()
    if SAMPLES.resolve() not in p.parents or not p.is_file() or p.suffix.lower() != ".wav":
        return None
    return p


TELEGRAM_LOG = DATA_DIR / "telegram_alerts.csv"   # written by the bot, read by the dashboard


def telegram_wanted(flag):
    """Telegram alerts are on with --telegram, with ECHOBIN_TELEGRAM=1, or simply when the bot
    token AND chat id are both set (that is how the hosted simulator turns them on: the host
    keeps those two values as secret settings). ECHOBIN_TELEGRAM=0 turns them off."""
    choice = os.environ.get("ECHOBIN_TELEGRAM", "").strip().lower()
    if choice in ("0", "false", "no", "off"):
        return False
    if flag or choice in ("1", "true", "yes", "on"):
        return True
    return bool(os.environ.get("ECHOBIN_TELEGRAM_BOT_TOKEN", "").strip()
                and os.environ.get("ECHOBIN_TELEGRAM_CHAT_ID", "").strip())


def telegram_start(want):
    """Runs the same worker bot as `echobin_host.py live` (FULL, REMINDER and EMPTIED
    messages, the "I'm on it" button, /status and /report), fed with the simulated levels.
    Only ONE program may listen for /status per bot token, so don't run this at the same
    time as echobin_host.py live or telegram_demo.py with the same bot.
    Always returns a notifier: without Telegram it still runs the alert engine, and its
    messages are recorded as "not_configured" (never as sent)."""
    sys.path.insert(0, str(ROOT))
    from echobin_telegram import WorkerNotifier   # reuse, do not copy the token logic
    notifier = WorkerNotifier.from_env(store=store()) if want else WorkerNotifier(store=store())
    fake_api = os.environ.get("ECHOBIN_TELEGRAM_API_BASE", "").strip()
    if fake_api:                                  # for tests with a fake Telegram server
        notifier.api_base = fake_api.rstrip("/")
    notifier.log_file = str(TELEGRAM_LOG)
    if want and not notifier.enabled:
        print("Telegram not configured; set ECHOBIN_TELEGRAM_BOT_TOKEN and "
              "ECHOBIN_TELEGRAM_CHAT_ID to enable phone alerts.")
    notifier.start()                              # records "not configured" when it is off
    return notifier


def telegram(bin_name, pct):
    if not state["telegram"]:
        print(f"[SIM] Telegram is OFF, so no message was sent for {bin_name} {pct}%. Set "
              "ECHOBIN_TELEGRAM_BOT_TOKEN and ECHOBIN_TELEGRAM_CHAT_ID (or pass --telegram).")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")     # always the latest data
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path, ctype):
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        if n > 100_000:
            raise ValueError("body too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            return self._file(HERE / "index.html", "text/html; charset=utf-8")
        if path == "/healthz":                    # for the hosting service's health check
            return self._json({"ok": True})
        if path == "/api/status":
            clf = state["classifier"]
            return self._json({"mode": clf.mode, "reason": state["reason"],
                               "public": state["public"], "teach": state["teach"],
                               "dashboard_url": state["dashboard_url"],
                               "model": clf.model_path.name if clf.mode == "model" else None,
                               "conf_min": CONF_MIN,
                               "data_dir": "sim_demo/SIMULATED_DATA" if state["public"] else str(DATA_DIR),
                               "full_alert": FULL_ALERT_PERCENT,
                               "telegram": state["telegram"],
                               "wokwi": state["wokwi"], "topic": state["topic"],
                               "health": health.overview(store_heartbeats(), mode="simulator")})
        if path == "/api/samples":
            return self._json(list_samples())
        if path == "/api/train_counts":
            return self._json({"counts": sim_trainer.counts(), "min": sim_trainer.MIN_PER_CLASS,
                               "good": sim_trainer.GOOD_PER_CLASS})
        if path == "/api/live":                   # read-only, polled by the page every 3 s
            try:
                return self._json(live_snapshot())
            except Exception as exc:              # never crash the page's poll
                return self._json({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 503)
        if path == "/api/dashboard_export":       # read-only, for the website dashboard
            return self._json(dashboard_export(self.path.partition("?")[2]))
        if path == "/api/models":
            clf = state["classifier"]
            if clf.mode != "model":
                return self._json([])
            return self._json(sim_trainer.list_models(ORIGINAL_MODEL, clf.model_path))
        if path.startswith("/samples/"):
            from urllib.parse import unquote
            p = safe_sample(unquote(path[len("/samples/"):]))
            if p:
                return self._file(p, "audio/wav")
        self.send_error(404)

    def _classify_and_reply(self, p, folder, sample_name, source):
        t0 = time.time()
        uid = services.new_uid()
        with lock:
            try:
                r = state["classifier"].classify(p, folder_label=folder)
                if not r.get("predicted") or r.get("confidence") is None:
                    raise ValueError("the classifier returned no prediction or confidence")
            except Exception as exc:
                services.report_error(store(), "classifier",
                                      f"Classification failed for {sample_name} "
                                      f"({type(exc).__name__}: {exc})", uid)
                return self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)
            r["bin"] = to_bin(r["predicted"], r["confidence"])
            r["mode"] = state["classifier"].mode
            r["sample"] = sample_name
            r["folder_label"] = folder
            r["source"] = source
            r["seconds"] = round(time.time() - t0, 2)
            r["uid"] = uid
            stamp = time.strftime(TS)
            append_row(DET_CSV, ["time", "predicted", "confidence", "sent_to_bin", "uid"],
                       [stamp, r["predicted"], f"{r['confidence']:.3f}", r["bin"], uid])
            try:
                # scripted mode has no real model scores, so none are stored
                services.record_detection(
                    store(), r["predicted"], r["confidence"], r["bin"], source="simulator",
                    uid=uid, ts=stamp, probs=r["probs"] if r["mode"] == "model" else None,
                    audio_ref=None if (state["public"] and source == "live mic") else sample_name,
                    captured_detail=f"SIMULATED: {source} {sample_name}",
                    sort_status="simulated")
                if r["mode"] == "model":
                    services.heartbeat(store(), "classifier", "ok",
                                       f"Last result {r['predicted']} at {r['confidence']:.0%}")
                else:
                    services.heartbeat(store(), "classifier", "off", "SCRIPTED mode: no AI "
                                       "runs, labels come from the sample folder")
            except Exception as exc:
                services.report_error(store(), "database", f"Detection not stored ({exc})", uid)
        print(f"[SIM] {r['sample']}: {r['predicted'].upper()} ({r['confidence']:.0%}) "
              f"-> bin {r['bin']}  [{r['mode']}, {source}]  {uid}")
        if state["wokwi"]:
            r["wokwi"] = send_to_wokwi(r)
            services.sort_sent(store(), uid, r["wokwi"]["sent"],
                               ("Sent to the Wokwi servo simulation over MQTT: " if r["wokwi"]["sent"]
                                else "Wokwi MQTT broker not reachable: ") + r["wokwi"]["line"],
                               status="simulated" if r["wokwi"]["sent"] else "failed")
        else:
            services.record_event(store(), "sort_not_sent", "SIMULATED: no hardware connected; "
                                  "the browser animation shows the chute", uid, "simulator")
        return self._json(r)

    def do_POST(self):
        # Live microphone drop: the browser sends a short WAV of a real impact.
        if self.path == "/api/classify_live":
            n = int(self.headers.get("Content-Length", 0) or 0)
            if n <= 44 or n > MAX_UPLOAD:
                return self._json({"error": "empty or too large recording"}, 400)
            LIVE_DIR.mkdir(exist_ok=True)
            p = LIVE_DIR / f"live_{time.strftime('%Y%m%d_%H%M%S')}_{int(time.time() * 1000) % 1000:03d}.wav"
            p.write_bytes(self.rfile.read(n))
            try:
                return self._classify_and_reply(p, "", f"live/{p.name}", "live mic")
            finally:
                if state["public"]:               # online: don't keep visitors' recordings
                    p.unlink(missing_ok=True)

        # Online without ECHOBIN_ALLOW_TEACH: one visitor must not change the model for all
        if not state["teach"] and self.path.split("?")[0] in (
                "/api/train_sample", "/api/train_undo", "/api/retrain", "/api/use_model"):
            return self._json({"ok": False, "error": "Teaching is turned off in the online demo."}, 403)

        # Teach mode: a labelled live-mic drop, saved for retraining (not classified)
        if self.path.startswith("/api/train_sample"):
            from urllib.parse import parse_qs, urlparse
            label = parse_qs(urlparse(self.path).query).get("label", [""])[0]
            n = int(self.headers.get("Content-Length", 0) or 0)
            if label not in sim_trainer.MATERIALS:
                return self._json({"error": "unknown material"}, 400)
            if n <= 44 or n > MAX_UPLOAD:
                return self._json({"error": "empty or too large recording"}, 400)
            d = sim_trainer.LIVE_TRAIN_DIR / label
            d.mkdir(parents=True, exist_ok=True)
            p = d / f"{label}_{time.strftime('%Y%m%d_%H%M%S')}_{int(time.time() * 1000) % 1000:03d}.wav"
            p.write_bytes(self.rfile.read(n))
            print(f"[TEACH] saved {label}/{p.name}")
            return self._json({"saved": f"{label}/{p.name}", "counts": sim_trainer.counts()})

        try:
            body = self._body()
        except ValueError:
            return self._json({"error": "bad json"}, 400)

        if self.path == "/api/train_undo":
            # Moves the newest drop of that material to training_live/_removed (not deleted)
            label = body.get("label", "")
            if label not in sim_trainer.MATERIALS:
                return self._json({"error": "unknown material"}, 400)
            files = sorted((sim_trainer.LIVE_TRAIN_DIR / label).glob("*.wav"))
            if not files:
                return self._json({"removed": None, "counts": sim_trainer.counts()})
            bin_dir = sim_trainer.LIVE_TRAIN_DIR / "_removed"
            bin_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(files[-1]), str(bin_dir / files[-1].name))
            print(f"[TEACH] removed {label}/{files[-1].name} (moved to training_live/_removed)")
            return self._json({"removed": f"{label}/{files[-1].name}", "counts": sim_trainer.counts()})

        if self.path == "/api/retrain":
            clf = state["classifier"]
            if clf.mode != "model":
                return self._json({"ok": False, "error": "Retraining needs the real model mode "
                                   "(YAMNet). The server is in SCRIPTED mode."})
            with lock:
                try:
                    r = sim_trainer.retrain(clf, progress=lambda m: print("[TEACH]", m))
                except Exception as exc:
                    import traceback
                    traceback.print_exc()
                    return self._json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            return self._json(r)

        if self.path == "/api/use_model":
            clf = state["classifier"]
            p = model_path_for(body.get("file", ""))
            if clf.mode != "model" or not p:
                return self._json({"ok": False, "error": "unknown model"}, 400)
            with lock:
                try:
                    clf.load_model(p)
                except Exception as exc:
                    return self._json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
                state["reason"] = f"{p.name} + YAMNet loaded"
                sim_trainer.MODELS_DIR.mkdir(exist_ok=True)
                ACTIVE_FILE.write_text(p.name)
            print(f"[SIM] Now using model {p.name}")
            return self._json({"ok": True, "model": p.name})

        if self.path == "/api/classify":
            p = safe_sample(body.get("sample", ""))
            if not p:
                return self._json({"error": "unknown sample"}, 400)
            folder = p.parent.name if p.parent != SAMPLES else ""
            return self._classify_and_reply(p, folder, p.relative_to(SAMPLES).as_posix(), "recorded WAV")

        if self.path == "/api/admin/alert":
            code, reply = admin_alert_action(body)
            return self._json(reply, code)

        if self.path == "/api/levels":
            levels = body.get("levels", {})
            alerts = []
            with lock:
                for b in BINS:
                    if b not in levels:
                        continue
                    try:
                        pct = max(0, min(100, int(round(float(levels[b])))))
                    except (TypeError, ValueError):
                        continue
                    changed = state["last_pct"].get(b) != pct
                    state["last_pct"][b] = pct
                    # The same path as a real reading: stored only when it changed, but the
                    # alert engine sees every reading (reminders need repeats).
                    decision = record_level(b, pct, write_row=changed)
                    sent = decision[0] if decision else None
                    if sent:
                        print(f"[SIM] Alert #{decision[1]}: {sent} message queued: {b} bin {pct}%")
                    if pct >= FULL_ALERT_PERCENT and state["alert_armed"][b]:
                        # firmware-style FULL sensor record (re-armed at 75%)
                        state["alert_armed"][b] = False
                        record_level(b, pct, kind="FULL")
                        print(f"[SIM] FULL ALERT: {b} bin {pct}% (simulated level)")
                        if not state["telegram"]:
                            alerts.append({"bin": b, "percent": pct})
                            telegram(b, pct)
                    elif pct <= FULL_ALERT_RESET_PERCENT:
                        state["alert_armed"][b] = True
                    if sent == "FULL" and state["telegram"]:   # page toast = a real alert
                        alerts.append({"bin": b, "percent": pct})
            return self._json({"alerts": alerts})

        self.send_error(404)


def main():
    ap = argparse.ArgumentParser(description="3Rhythm Simulator server")
    ap.add_argument("--model", default=None,
                    help="model file (default: the one picked on the page, else model_v2.joblib)")
    ap.add_argument("--scripted", action="store_true", help="no AI: label = sample folder name")
    ap.add_argument("--fresh", action="store_true",
                    help="move old SIMULATED_DATA aside and start empty")
    ap.add_argument("--telegram", action="store_true",
                    help="send real Telegram alerts (needs the ECHOBIN_TELEGRAM_* variables)")
    ap.add_argument("--wokwi", action="store_true",
                    help="send each result to the Wokwi sketch over public MQTT")
    ap.add_argument("--topic", default=MQTT_TOPIC, help="MQTT topic (must match the sketch)")
    ap.add_argument("--mqtt-host", default=MQTT_HOST)
    ap.add_argument("--public", action="store_true", default=env_on("ECHOBIN_PUBLIC"),
                    help="online mode for a public URL (also ECHOBIN_PUBLIC=1)")
    ap.add_argument("--host", default=os.environ.get("ECHOBIN_HOST"),
                    help="address to listen on (default 127.0.0.1, or 0.0.0.0 with --public)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8765)))
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    host = args.host or ("0.0.0.0" if args.public else "127.0.0.1")
    state["public"] = args.public
    state["teach"] = (not args.public) or env_on("ECHOBIN_ALLOW_TEACH")
    state["dashboard_url"] = os.environ.get("ECHOBIN_DASHBOARD_URL",
                                            "" if args.public else "http://localhost:8501")

    if args.fresh and DATA_DIR.exists():
        backup = HERE / f"SIMULATED_DATA_old_{time.strftime('%Y%m%d_%H%M%S')}"
        shutil.move(str(DATA_DIR), str(backup))
        print("Old demo data moved to", backup)
    DATA_DIR.mkdir(exist_ok=True)
    SAMPLES.mkdir(exist_ok=True)

    model = args.model
    if model is None:
        model = ORIGINAL_MODEL
        if ACTIVE_FILE.exists():
            picked = model_path_for(ACTIVE_FILE.read_text().strip())
            if picked:
                model = picked
    state["store"] = Store(DB_PATH)
    state["classifier"], state["reason"] = load_classifier(model, args.scripted)
    services.heartbeat(state["store"], "classifier",
                       "ok" if state["classifier"].mode == "model" else "off",
                       state["reason"] if state["classifier"].mode == "model" else
                       f"SCRIPTED mode: no AI runs, labels come from the sample folder "
                       f"({state['reason']})")
    services.heartbeat(state["store"], "simulator", "ok", "Started")
    state["notifier"] = telegram_start(telegram_wanted(args.telegram))
    state["telegram"] = state["notifier"].enabled
    print("Telegram alerts: " + ("ON (FULL at %d%%, re-armed after emptying)" % FULL_ALERT_PERCENT
                                 if state["telegram"] else "OFF"))
    state["wokwi"], state["topic"], state["mqtt_host"] = args.wokwi, args.topic, args.mqtt_host
    if args.wokwi:
        print(f"Wokwi bridge ON: results go to {args.mqtt_host}:{MQTT_PORT} topic {args.topic}")
        try:
            mqtt_publish(args.mqtt_host, MQTT_PORT, args.topic, "PING")
            print("MQTT broker reachable.")
        except OSError as exc:
            print(f"WARNING: MQTT broker not reachable ({exc}). Check internet; "
                  "some school/office networks block port 1883.")
    n = len(list_samples())
    print(f"Mode: {state['classifier'].mode.upper()} ({state['reason']})")
    print(f"WAV samples found: {n}  (put them in {SAMPLES}/<glass|metal|paper|plastic>/)")
    print(f"Simulated data folder for the dashboard: {DATA_DIR}")

    if args.public:
        print(f"ONLINE mode: listening on {host}:{args.port}. Teach panel: "
              f"{'ON' if state['teach'] else 'OFF'}. Visitors' mic recordings are not kept.")
    url = f"http://127.0.0.1:{args.port}"
    threading.Thread(target=level_heartbeat, daemon=True).start()
    srv = ThreadingHTTPServer((host, args.port), Handler)
    print(f"\nOpen {url}   (Ctrl+C to stop)")
    if not args.no_browser and not args.public:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
