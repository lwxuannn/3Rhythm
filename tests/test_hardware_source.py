"""
The website dashboard with the real hardware as its data source (ECHOBIN_SIM_URL points at
the hardware laptop instead of the simulator).

    python -m unittest tests.test_hardware_source         # from the repo root

A small fake laptop on 127.0.0.1 answers the dashboard; nothing leaves this computer.
"""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "dashboard")]

import data  # noqa: E402
import router  # noqa: E402
import sim_link  # noqa: E402
from echobin_core import services  # noqa: E402
from echobin_core.store import Store  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402

CODE = "private-code"
ADMIN_PAGES = [page for entries in router.MENU.values() for page, _, _ in entries]


def shown(node):
    """Everything a part of the page sends to the browser, as one text."""
    children = getattr(node, "children", None)
    if children:
        return "\n".join(shown(c) for c in children.values())
    return str(getattr(node, "proto", ""))


class FakeSource:
    """Answers GET /<code>/api/dashboard_export like the simulator or the hardware laptop."""

    def __init__(self, folder, marks):
        self.store = Store(folder / "echobin.db")
        services.record_detection(self.store, "glass", 0.9, "glass", source="hardware")
        services.heartbeat(self.store, "esp32", "ok", "Streaming audio")
        services.heartbeat(self.store, "host", "ok", "running")
        self.marks, outer = marks, self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps(outer.reply()).encode()
                self.send_response(200 if CODE in self.path else 404)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/{CODE}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reply(self):
        with self.store.tx() as conn:
            tables = {}
            for name in sim_link.INCREMENTAL + sim_link.SNAPSHOT:
                cur = conn.execute(f"SELECT * FROM {name}")
                tables[name] = {"columns": [d[0] for d in cur.description],
                                "rows": [list(r) for r in cur.fetchall()]}
        return {"session": "s1", "server_time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "server_utc_offset": 28800, "telegram": False, "telegram_log": [],
                "detections": [], "levels_csv": [], "levels_db": [], "tables": tables,
                **self.marks}

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for p in (mock.patch.object(sim_link, "MIN_SECONDS_BETWEEN_CALLS", 0),
                  mock.patch.dict(sim_link._last, {"at": 0.0, "status": None})):
            p.start()
            self.addCleanup(p.stop)

    def source(self, name, **marks):
        folder = self.dir / name
        folder.mkdir()
        fake = FakeSource(folder, marks)
        self.addCleanup(fake.close)
        return fake

    def drops(self):
        path = self.dir / "web" / "echobin.db"
        if not path.exists():
            return 0
        conn = sqlite3.connect(path)
        try:
            return conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0]
        finally:
            conn.close()


class Link(Base):
    def test_hardware_is_accepted_and_named(self):
        s = sim_link.sync(self.source("hw", simulated=False, source="hardware").url, self.dir / "web")
        self.assertTrue(s["ok"], s["message"])
        self.assertEqual((s["kind"], self.drops()), ("hardware", 1))

    def test_simulator_still_works(self):
        s = sim_link.sync(self.source("sim", simulated=True).url, self.dir / "web")
        self.assertEqual((s["ok"], s["kind"]), (True, "simulation"))

    def test_unmarked_data_is_refused(self):
        s = sim_link.sync(self.source("odd", simulated=False).url, self.dir / "web")
        self.assertFalse(s["ok"])
        self.assertEqual(self.drops(), 0)

    def test_simulated_rows_never_stay_after_switching_to_hardware(self):
        sim_link.sync(self.source("sim", simulated=True).url, self.dir / "web")
        self.assertEqual(self.drops(), 1)
        with mock.patch.object(sim_link, "_fetch", side_effect=OSError("laptop off")):
            s = sim_link.sync("https://example.trycloudflare.com/x", self.dir / "web")
        self.assertEqual((s["ok"], s["kind"], self.drops()), (False, "hardware", 0))
        self.assertIn("hardware laptop", s["message"])

    def test_last_hardware_rows_stay_while_the_laptop_is_off(self):
        hw = self.source("hw", simulated=False, source="hardware")
        sim_link.sync(hw.url, self.dir / "web")
        with mock.patch.object(sim_link, "_fetch", side_effect=OSError("laptop off")):
            s = sim_link.sync(hw.url, self.dir / "web")
        self.assertEqual((s["ok"], s["kind"], self.drops()), (False, "hardware", 1))


class Pages(Base):
    def test_pages_name_the_hardware_and_hide_its_address(self):
        hw = self.source("hw", simulated=False, source="hardware")
        with mock.patch.dict(os.environ, {"ECHOBIN_SIM_URL": hw.url}), \
                mock.patch.object(tempfile, "tempdir", str(self.dir)), \
                mock.patch.object(data, "fetch", None):      # cloud_app.py sets it
            at = AppTest.from_file(str(ROOT / "dashboard" / "cloud_app.py"), default_timeout=60)
            at.session_state["signed_in"] = True
            at.run()
            at.switch_page(ADMIN_PAGES[0]).run()     # the first visit fetches the data
            for page in ADMIN_PAGES:
                with self.subTest(page=page):
                    at.switch_page(page).run()
                    self.assertFalse(at.exception)
                    side, text = shown(at.sidebar), shown(at.sidebar) + shown(at.main)
                    self.assertNotIn(CODE, text)
                    self.assertNotIn("Simulated", text)
                    self.assertNotIn("from the simulator", text)
                    self.assertNotIn("Simulator link", text)
                    self.assertIn("Live data from the real", side)
        self.assertEqual(at.session_state["data_source"]["kind"], "hardware")


if __name__ == "__main__":
    unittest.main()
