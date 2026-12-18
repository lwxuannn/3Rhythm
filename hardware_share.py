"""
Shares the REAL hardware data in echobin.db with the website dashboard (Streamlit).

    python hardware_share.py                 share through a Cloudflare tunnel
    python hardware_share.py --no-tunnel     only on this laptop, for testing

Run it next to `echobin_host.py live`. It answers the same request as the simulator
(GET /api/dashboard_export), but marks the data as hardware, not simulated. It can only READ
the database, and it answers only at an address that contains a random code, so the link
works like a password: give it only to whoever edits the Streamlit app's secrets.

The address is new every time this starts. Needs cloudflared.exe from Cloudflare, in
C:\\Users\\<you>\\cloudflared\\ or on the PATH.
"""
import argparse
import json
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from echobin_core.config import data_dir, settings

TS = "%Y-%m-%d %H:%M:%S"
INCREMENTAL = ("detections", "events", "bin_levels", "review_log")
SNAPSHOT = ("alerts", "notifications", "collections", "bin_state", "heartbeats")
MAX_ROWS = 5000
SNAPSHOT_ROWS = 500
SETTLE_SECONDS = settings.sort_confirm_s + 45    # the host expires a sort every 30 s


def read_tables(conn, last_ids):
    out = {}
    # The website copies a detection once and never again, so it is sent only after its
    # servo sequence was confirmed (or given up on).
    recent = (datetime.now() - timedelta(seconds=SETTLE_SECONDS)).strftime(TS)
    waiting = conn.execute("SELECT MIN(id) FROM detections WHERE ts > ? AND "
                           "sort_status IN ('pending', 'sent')", (recent,)).fetchone()[0]
    for table in INCREMENTAL:
        limit = waiting if table == "detections" and waiting else sys.maxsize
        cur = conn.execute(f"SELECT * FROM {table} WHERE id > ? AND id < ? ORDER BY id LIMIT ?",
                           (last_ids.get(table, 0), limit, MAX_ROWS))
        out[table] = (cur, cur.fetchall())
    for table in SNAPSHOT:
        cur = conn.execute(f"SELECT * FROM {table} ORDER BY rowid DESC LIMIT ?", (SNAPSHOT_ROWS,))
        out[table] = (cur, cur.fetchall())
    tables = {t: {"columns": [d[0] for d in cur.description], "rows": [list(r) for r in rows]}
              for t, (cur, rows) in out.items()}
    det = tables["detections"]
    if "audio_ref" in det["columns"]:                  # a file path on this laptop
        i = det["columns"].index("audio_ref")
        for row in det["rows"]:
            row[i] = None
    return tables


def export(db_path, query):
    asked = parse_qs(query)

    def num(name):
        try:
            return max(0, int(asked.get(name, ["0"])[0]))
        except ValueError:
            return 0

    conn = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    try:
        tables = read_tables(conn, {t: num(f"{t}_id") for t in INCREMENTAL})
        first = conn.execute("SELECT uid FROM detections ORDER BY id LIMIT 1").fetchone()
        reviews = conn.execute("SELECT COALESCE(MAX(id), 0) FROM review_log").fetchone()[0]
        bot = conn.execute("SELECT state FROM heartbeats WHERE component='telegram'").fetchone()
    finally:
        conn.close()
    now = time.time()
    return {"simulated": False, "source": "hardware",
            # The website drops its copy and reads everything again when this changes: when
            # echobin.db starts over, and after a review on the laptop dashboard (which
            # edits a detection the website already has).
            "session": f"hardware-{first[0] if first else 'empty'}-r{reviews}",
            "server_time": time.strftime(TS, time.localtime(now)), "server_epoch": round(now, 3),
            "server_utc_offset": time.localtime(now).tm_gmtoff,
            "mode": "model", "telegram": bool(bot and bot[0] == "ok"), "telegram_log": [],
            "full_alert": settings.alert_percent, "full_reset": settings.emptied_percent,
            "emptied_percent": settings.emptied_percent, "conf_min": settings.conf_min,
            "review_confidence": settings.review_confidence, "admin_actions": False,
            "detections": [], "levels_csv": [], "levels_db": [], "tables": tables}


def make_server(db_path, code, port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parts = urlsplit(self.path)
            if not secrets.compare_digest(parts.path.encode(),
                                          f"/{code}/api/dashboard_export".encode()):
                self.send_error(404)
                return
            try:
                status, reply = 200, export(db_path, parts.query)
            except sqlite3.Error as exc:
                print(f"The database could not be read: {exc}")
                status, reply = 503, {"error": "database not readable"}
            body = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):                  # the address holds the code
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def find_cloudflared():
    own = Path.home() / "cloudflared" / "cloudflared.exe"
    return str(own) if own.exists() else shutil.which("cloudflared")


def run_tunnel(exe, port, code):
    # http2, not the default QUIC: QUIC timed out on a phone hotspot.
    proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--protocol", "http2",
                             "--url", f"http://127.0.0.1:{port}"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace")
    address, connected, shown = None, False, False
    try:
        for line in proc.stdout:
            found = re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", line)
            address = address or (found and found.group(0))
            connected = connected or "Registered tunnel connection" in line
            if "Tunnel not found" in line:
                # Cloudflare deletes a free tunnel whose laptop was offline for a while.
                print("\nThe connection was lost for too long, so the old address is gone.")
                return
            if " ERR " in line:
                print(line.strip())
            if address and connected and not shown:
                shown = True
                print("\nSharing is ON. Put this line in the Streamlit app's Settings > Secrets:\n")
                print(f'ECHOBIN_SIM_URL = "{address}/{code}"\n')
                print("The address can take a minute or two to start working.")
                print("Keep this window open. Ctrl+C stops sharing.", flush=True)
        print("The tunnel stopped.")
    finally:
        proc.terminate()
        proc.wait()


def main():
    ap = argparse.ArgumentParser(description="Share the real hardware data with the website")
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--no-tunnel", action="store_true")
    args = ap.parse_args()
    db_path = Path(data_dir()) / "echobin.db"
    if not db_path.exists():
        print(f"No {db_path} yet. Run echobin_host.py live first.")
        return 1
    exe = None if args.no_tunnel else find_cloudflared()
    if not args.no_tunnel and not exe:
        print("cloudflared.exe was not found (see the top of this file).")
        return 1
    code = secrets.token_urlsafe(24)
    server = make_server(db_path, code, args.port)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        if exe:
            while True:
                print("Opening the tunnel...", flush=True)
                run_tunnel(exe, args.port, code)
                print("Trying again in 10 seconds. The new address must replace the old one in "
                      "the Streamlit secrets.", flush=True)
                time.sleep(10)
        print(f"http://127.0.0.1:{args.port}/{code}", flush=True)
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("Sharing stopped.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
