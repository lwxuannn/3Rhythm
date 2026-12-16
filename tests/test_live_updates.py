"""
Live updates: the simulator page and the dashboard show changes made by other components
without a browser refresh.

    python -m unittest tests.test_live_updates            # from the repo root

Part 1 (always runs, no browser):
    * the dashboard's change signature moves when only an UPDATE happened (an alert
      acknowledged in Telegram), so its query cache never shows stale data
    * the simulator link does not rewrite unchanged snapshot tables (no needless re-reads)
    * the simulator's read-only GET /api/live shows the worker who pressed "I'm on it"

Part 2 (real browser, skipped without `pip install playwright` and Chrome/Chromium):
starts the REAL simulator (scripted mode) with a FAKE Telegram server, and the REAL
dashboard website version (streamlit run dashboard/cloud_app.py) pointing at it, then
checks tests A-F from the live-update spec in two open tabs that are never reloaded.
Nothing is sent to the real Telegram. Set LIVE_SOAK_SECONDS to change the length of test F
(default 60 s).
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "dashboard"))
sys.path.insert(0, str(ROOT / "sim_demo"))

from test_telegram_alerts import CHAT, FakeTelegram, Simulator, copy_project, free_port, wait_for  # noqa: E402

PASSWORD = "live-test-password"
ADMIN_KEY = "live-test-admin-key"


def ack_update(bin_name, name="Aina", message_id=101):
    return {"callback_query": {"id": f"cb-{time.time()}", "data": f"ack:{bin_name}",
                               "from": {"first_name": name},
                               "message": {"message_id": message_id, "chat": {"id": int(CHAT)}}}}


class SimulatorWithTelegram:
    def __enter__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="3rhythm_live_"))
        copy_project(self.tmp)
        self.tg = FakeTelegram()
        self.sim = Simulator(self.tmp, {"ECHOBIN_TELEGRAM_BOT_TOKEN": "123:fake-token",
                                        "ECHOBIN_TELEGRAM_CHAT_ID": CHAT,
                                        "ECHOBIN_TELEGRAM_API_BASE": self.tg.url,
                                        "ECHOBIN_ADMIN_API_KEY": ADMIN_KEY})
        return self

    def __exit__(self, *exc):
        self.sim.stop()
        self.tg.close()
        shutil.rmtree(self.tmp, ignore_errors=True)


# --------------------------------------------------------------------------- part 1
class DataLayer(unittest.TestCase):
    def test_signature_moves_on_update_only_change(self):
        import data
        from echobin_core.alerts import AlertEngine
        from echobin_core.store import Store
        tmp = Path(tempfile.mkdtemp())
        try:
            store = Store(tmp / "echobin.db")
            engine = AlertEngine(store, channel_enabled=False)
            engine.evaluate("glass", 85)
            ok, before = data._signature(tmp / "echobin.db")
            self.assertTrue(ok)
            alert_id = engine.open_alerts()[0]["id"]
            engine.acknowledge(alert_id, "Admin")           # an UPDATE, no new rows
            ok, after = data._signature(tmp / "echobin.db")
            self.assertTrue(ok)
            self.assertNotEqual(before, after)
            ok, again = data._signature(tmp / "echobin.db")
            self.assertEqual(after, again, "no change -> same signature (cache stays valid)")
            store.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_signature_reports_a_missing_or_broken_database(self):
        import data
        tmp = Path(tempfile.mkdtemp())
        try:
            ok, why = data._signature(tmp / "echobin.db")
            self.assertFalse(ok)
            self.assertFalse((tmp / "echobin.db").exists(), "a check never creates the file")
            (tmp / "echobin.db").write_bytes(b"this is not a database" * 100)
            ok, why = data._signature(tmp / "echobin.db")
            self.assertFalse(ok)
            self.assertIn("DatabaseError", why)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_unchanged_snapshot_tables_are_not_rewritten(self):
        import echobin_db as db
        import sim_link
        tmp = Path(tempfile.mkdtemp())
        try:
            conn = db.connect(tmp / "echobin.db")
            block = {"columns": ["bin", "percent", "ts", "epoch", "prev_percent", "prev_ts", "armed"],
                     "rows": [["glass", 85, "2026-12-16 10:00:00", 1.0, None, None, 0]]}
            seen = {}
            with conn:
                _, written = sim_link._copy_tables(conn, {"bin_state": block}, sim_link.timedelta(0), seen)
            self.assertEqual(written, 1)
            with conn:
                _, written = sim_link._copy_tables(conn, {"bin_state": block}, sim_link.timedelta(0), seen)
            self.assertEqual(written, 0, "same snapshot -> nothing written")
            block["rows"][0][1] = 40
            with conn:
                _, written = sim_link._copy_tables(conn, {"bin_state": block}, sim_link.timedelta(0), seen)
            self.assertEqual(written, 1)
            self.assertEqual(conn.execute("SELECT percent FROM bin_state").fetchone()[0], 40)
            conn.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class LiveEndpoint(unittest.TestCase):
    def test_im_on_it_appears_in_api_live(self):
        with SimulatorWithTelegram() as env:
            sim, tg = env.sim, env.tg
            sim.levels(glass=10, metal=10, plastic=85, paper=10, reject=10)
            live = sim.get("/api/live")
            self.assertEqual(live["levels"]["plastic"]["percent"], 85)
            self.assertEqual(live["alerts"][0]["status"], "new")
            tg.push(ack_update("plastic"))
            self.assertTrue(wait_for(lambda: sim.get("/api/live")["alerts"][0]["status"] == "in_progress"))
            live = sim.get("/api/live")
            self.assertEqual(live["alerts"][0]["worker"], "Aina")
            self.assertTrue(any(n["kind"] == "ACK" and n["body"] == "telegram"
                                for n in live["notifications"]))
            # reading /api/live many times changes nothing and sends nothing
            sent = len(tg.sent())
            n_before = live["counts"]
            for _ in range(20):
                again = sim.get("/api/live")
            self.assertEqual(again["counts"], n_before)
            time.sleep(1)
            self.assertEqual(len(tg.sent()), sent)


# --------------------------------------------------------------------------- part 2
def _browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None, None
    for exe in (os.environ.get("CHROME_PATH"), "/usr/bin/google-chrome", "/usr/bin/chromium",
                "/usr/bin/chromium-browser"):
        if exe and Path(exe).exists():
            return sync_playwright, exe
    return sync_playwright, None


class Dashboard:
    """streamlit run dashboard/cloud_app.py, pointing at the test simulator."""

    def __init__(self, sim_url, tmp):
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        (tmp / "dash_tmp").mkdir(exist_ok=True)
        env = dict(os.environ, ECHOBIN_SIM_URL=sim_url, ECHOBIN_ADMIN_PASSWORD=PASSWORD,
                   ECHOBIN_ADMIN_API_KEY=ADMIN_KEY, TMPDIR=str(tmp / "dash_tmp"),
                   PYTHONUNBUFFERED="1")
        self.log_path = tmp / "dashboard.log"
        self.log = open(self.log_path, "w", encoding="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "streamlit", "run", str(ROOT / "dashboard" / "cloud_app.py"),
             "--server.port", str(self.port), "--server.headless", "true",
             "--browser.gatherUsageStats", "false"],
            cwd=ROOT, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        if not wait_for(self._up, 60):
            self.stop()
            raise RuntimeError("dashboard did not start:\n" + self.log_path.read_text())

    def _up(self):
        try:
            urllib.request.urlopen(self.url + "/_stcore/health", timeout=1)
            return True
        except OSError:
            return False

    def stop(self):
        self.proc.terminate()
        self.proc.wait(15)
        self.log.close()


def text_appears(page, text, seconds):
    """Seconds until `text` is on the page (never reloading it), or None."""
    start = time.time()
    try:
        page.wait_for_function("t => document.body.innerText.includes(t)", arg=text,
                               timeout=seconds * 1000, polling=250)
    except Exception:
        return None
    return time.time() - start


SYNC, EXE = _browser()


@unittest.skipUnless(SYNC and EXE, "needs `pip install playwright` and Chrome/Chromium")
class LiveInTheBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = SimulatorWithTelegram().__enter__()
        cls.sim, cls.tg = cls.env.sim, cls.env.tg
        cls.sim.levels(glass=20, metal=35, plastic=45, paper=60, reject=10)
        cls.dash = Dashboard(cls.sim.url, cls.env.tmp)
        cls.pw = SYNC().start()
        cls.browser = cls.pw.chromium.launch(executable_path=EXE, args=["--no-sandbox"])
        cls.errors = []
        cls.simpage = cls.browser.new_page(viewport={"width": 1500, "height": 1000})
        cls.simpage.on("pageerror", lambda e: cls.errors.append(str(e)))
        cls.simpage.goto(cls.sim.url)
        cls.board = cls.browser.new_page(viewport={"width": 1440, "height": 1000})
        cls.board.goto(cls.dash.url + "/Login")
        cls.board.get_by_label("Admin password").fill(PASSWORD)
        cls.board.get_by_role("button", name="Sign in").click()
        cls.board.wait_for_url("**/Dashboard", timeout=30000)
        cls.loads = {"sim": 0, "board": 0}       # full page loads after the first one
        cls.simpage.on("load", lambda *_: cls.loads.__setitem__("sim", cls.loads["sim"] + 1))
        cls.board.on("load", lambda *_: cls.loads.__setitem__("board", cls.loads["board"] + 1))

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.dash.stop()
        cls.env.__exit__(None, None, None)

    def go(self, label):
        """Open a dashboard page with its menu link (in-app navigation, not a reload)."""
        self.board.get_by_role("link", name=label).first.click()
        self.board.wait_for_url(f"**/{label if label != 'Overview' else 'Dashboard'}")
        self.assertIsNotNone(text_appears(self.board, "LIVE · Connected to the simulator", 20))

    def set_slider(self, bin_name, value):
        self.simpage.evaluate(
            """([b, v]) => { const r = document.getElementById('rg-' + b);
                             r.value = v; r.dispatchEvent(new Event('input')); }""",
            [bin_name, value])

    def test_live_updates(self):
        sim, tg, board, simpage = self.sim, self.tg, self.board, self.simpage
        report = {}

        # A: bin fullness changed on the simulator page -> dashboard (Bins page)
        self.go("Bins")
        self.set_slider("glass", 64)
        report["A"] = text_appears(board, "64%", 15)
        self.assertIsNotNone(report["A"], "A: dashboard shows the simulator's new level")

        # B: bin fullness changed by another component (an HTTP client, like a second page or
        # a script) -> the simulator page and the dashboard
        sim.levels(metal=57)
        report["B_sim"] = text_appears(simpage, "57%", 10)
        report["B_dash"] = text_appears(board, "57%", 15)
        self.assertIsNotNone(report["B_sim"], "B: simulator page adopts the new level")
        self.assertEqual(simpage.input_value("#rg-metal"), "57")
        self.assertIsNotNone(report["B_dash"], "B: dashboard shows it")

        # C: a FULL alert, then "I'm on it" pressed in (fake) Telegram
        self.go("Alerts")
        sim.levels(plastic=85)
        self.assertTrue(wait_for(lambda: any("BIN FULLNESS ALERT" in p["text"]
                                             for p in tg.sent()), 10), "C: alert sent once")
        self.assertIsNotNone(text_appears(board, "Nobody has responded yet", 15))
        self.assertIsNotNone(text_appears(simpage, "Nobody has responded yet", 10))
        tg.push(ack_update("plastic"))
        report["C_sim"] = text_appears(simpage, "Aina is emptying it", 10)
        report["C_dash"] = text_appears(board, "Aina is emptying it", 10)
        self.assertIsNotNone(report["C_sim"], "C: simulator shows the worker")
        self.assertIsNotNone(report["C_dash"], "C: dashboard shows the worker")
        self.assertLess(report["C_dash"], 6.5, "C: within about 3-5 s (plus the bot's poll)")

        # D: emptying completed (the bin is emptied on the simulator page)
        simpage.click("#em-plastic")
        report["D_sim"] = text_appears(simpage, "Emptied: sensor read 0%", 10)
        report["D_dash"] = text_appears(board, "Nothing is waiting", 15)
        self.assertIsNotNone(report["D_sim"], "D: simulator shows the alert resolved")
        self.assertIsNotNone(report["D_dash"], "D: dashboard shows no open alert")
        self.assertEqual(sim.get("/api/live")["levels"]["plastic"]["percent"], 0)

        # D2: "Mark emptied" on the dashboard -> the simulator page
        sim.levels(paper=90)
        self.go("Alerts")
        self.assertIsNotNone(text_appears(board, "Nobody has responded yet", 15))
        board.get_by_role("button", name="Mark emptied").first.click()
        report["D2_sim"] = text_appears(simpage, "Marked emptied by", 10)
        self.assertIsNotNone(report["D2_sim"], "D2: simulator shows the dashboard's action")

        # F: left open; no repeated messages, no new records, no growing page
        sent, before = len(tg.sent()), sim.get("/api/live")["counts"]
        nodes = []
        soak = int(os.environ.get("LIVE_SOAK_SECONDS", "60"))
        for _ in range(max(2, soak // 15)):
            time.sleep(15)
            nodes.append(board.evaluate("document.querySelectorAll('*').length"))
        self.assertEqual(len(tg.sent()), sent, "F: no repeated Telegram messages")
        self.assertEqual(sim.get("/api/live")["counts"], before, "F: no duplicate records")
        self.assertLessEqual(max(nodes) - min(nodes), 25, f"F: page does not grow {nodes}")
        report["F_nodes"] = nodes

        # E: the simulator stops -> both say so, nothing crashes; it comes back by itself
        sim.proc.terminate()
        sim.proc.wait(10)
        report["E_sim"] = text_appears(simpage, "Not live", 20)
        report["E_dash"] = text_appears(board, "Not live", 20)
        self.assertIsNotNone(report["E_sim"], "E: simulator page warns")
        self.assertIsNotNone(report["E_dash"], "E: dashboard warns")
        self.assertEqual(board.locator("[data-testid='stException']").count(), 0)

        self.assertEqual(self.loads, {"sim": 0, "board": 0}, "no page was reloaded")
        self.assertEqual(self.errors, [], "no script errors on the simulator page")
        print("\nLive update timings (seconds until shown, no reload):",
              json.dumps({k: (round(v, 1) if isinstance(v, float) else v)
                          for k, v in report.items()}))


class LockedDatabase(unittest.TestCase):
    """E on the laptop: echobin.db cannot be read (locked by another program) -> the page
    warns and keeps the last data instead of crashing."""

    def test_locked_database_shows_warning(self):
        from streamlit.testing.v1 import AppTest
        import echobin_db as db
        tmp = Path(tempfile.mkdtemp())
        old = os.environ.get("ECHOBIN_DATA_DIR")
        os.environ["ECHOBIN_DATA_DIR"] = str(tmp)
        try:
            conn = db.connect(tmp / "echobin.db")
            with conn:
                conn.execute("INSERT INTO detections(ts, predicted, confidence, sent_to_bin) "
                             "VALUES('2026-12-16 10:00:00', 'glass', 0.9, 'glass')")
            conn.close()
            at = AppTest.from_file(str(ROOT / "dashboard" / "app_pages" / "Bins.py"),
                                   default_timeout=30)
            at.session_state["signed_in"] = True
            at.session_state["live_mode"] = False
            at.run()
            self.assertFalse(at.exception, at.exception)
            self.assertIn("Connected to the database", " ".join(h.body for h in at.get("html")))
            # lock it: an exclusive transaction from another connection
            locker = sqlite3.connect(tmp / "echobin.db", timeout=1)
            locker.execute("PRAGMA locking_mode=EXCLUSIVE")
            locker.execute("BEGIN EXCLUSIVE")
            try:
                at.run()
                self.assertFalse(at.exception, at.exception)
                html = " ".join(h.body for h in at.get("html"))
                self.assertIn("Not live", html)
                self.assertTrue(any("could not be read" in w.value or "last data" in w.value
                                    for w in at.warning), [w.value for w in at.warning])
            finally:
                locker.rollback()
                locker.close()
            at.run()
            self.assertIn("Connected to the database", " ".join(h.body for h in at.get("html")))
        finally:
            if old is None:
                os.environ.pop("ECHOBIN_DATA_DIR", None)
            else:
                os.environ["ECHOBIN_DATA_DIR"] = old
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
