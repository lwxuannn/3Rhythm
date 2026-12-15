"""
End-to-end test of the 3Rhythm bin-full alerts: simulator -> bot -> Telegram -> dashboard.

It starts the REAL simulator server (sim_demo/sim_server.py, scripted mode) in a temporary
copy of the project, with a FAKE Telegram server standing in for api.telegram.org. Nothing
is sent to the real Telegram and your SIMULATED_DATA folder is not touched.

    python sim_demo/test_telegram_alerts.py

What it checks (the scenarios from the alert spec):
    A  50%                -> no message
    B  80% (threshold)    -> exactly one FULL alert, in the 3Rhythm alert format
    C  85%, 95%           -> no duplicate alert (reminders follow REMIND_MINUTES)
    D  20% (emptied)      -> EMPTIED message, alert state reset
    E  85% again          -> a new FULL alert
    F  /status, /help, /id and the "I'm on it" button still work; the dashboard link
       (dashboard/sim_link.py) shows the bot's real log on the Alerts page
plus: Telegram errors are logged and retried, and Telegram stays off without settings.
"""
import csv
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CHAT = "-100777"


class FakeTelegram:
    """Records every Bot API call. getUpdates hands out the updates you push()."""

    def __init__(self):
        self.calls = []                 # (method, params)
        self.updates = []
        self.fail_next = []             # (http code, json body) answers for the next sendMessage calls
        self.lock = threading.Lock()
        self.next_id = 100
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                method = self.path.rsplit("/", 1)[-1]
                n = int(self.headers.get("Content-Length", 0))
                params = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}
                code, body = fake.answer(method, params)
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.handle_error = lambda *a: None   # a client hanging up mid long-poll
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, method, params):
        if method == "getUpdates":
            time.sleep(0.2)
            with self.lock:
                ups, self.updates = self.updates, []
            return 200, {"ok": True, "result": ups}
        with self.lock:
            self.calls.append((method, params))
            if method == "sendMessage" and self.fail_next:
                return self.fail_next.pop(0)
            self.next_id += 1
            return 200, {"ok": True, "result": {"message_id": self.next_id}}

    def push(self, update):
        with self.lock:
            self.next_id += 1
            update["update_id"] = self.next_id
            self.updates.append(update)

    def sent(self, method="sendMessage"):
        with self.lock:
            return [p for m, p in self.calls if m == method]

    def close(self):
        self.server.shutdown()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def copy_project(dest):
    """The files the simulator needs, in the same layout as the repo (and online_demo/)."""
    (dest / "sim_demo").mkdir(parents=True)
    (dest / "dashboard").mkdir()
    shutil.copy2(ROOT / "echobin_telegram.py", dest)
    shutil.copytree(ROOT / "echobin_core", dest / "echobin_core",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(ROOT / "dashboard" / "echobin_db.py", dest / "dashboard")
    for name in ("sim_server.py", "sim_classifier.py", "sim_trainer.py", "index.html"):
        shutil.copy2(HERE / name, dest / "sim_demo")


def wait_for(check, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.1)
    return check()


class Simulator:
    def __init__(self, folder, env_extra, args=()):
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        env = {k: v for k, v in os.environ.items() if not k.startswith("ECHOBIN_TELEGRAM")}
        env.update(env_extra, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        self.log_path = folder / "server.log"
        self.log = open(self.log_path, "w", encoding="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, str(folder / "sim_demo" / "sim_server.py"), "--scripted",
             "--no-browser", "--port", str(self.port), *args],
            cwd=folder, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        if not wait_for(self._up, 60):
            self.stop()
            raise RuntimeError("simulator did not start:\n" + self.output())

    def _up(self):
        try:
            urllib.request.urlopen(self.url + "/healthz", timeout=1)
            return True
        except OSError:
            return False

    def get(self, path):
        with urllib.request.urlopen(self.url + path, timeout=10) as r:
            return json.loads(r.read())

    def levels(self, **pct):
        req = urllib.request.Request(self.url + "/api/levels", method="POST",
                                     data=json.dumps({"levels": pct}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def output(self):
        self.log.flush()
        return self.log_path.read_text(encoding="utf-8", errors="replace")

    def stop(self):
        self.proc.terminate()
        self.proc.wait(10)
        self.log.close()


class SimulatorTelegramAlerts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="3rhythm_tg_"))
        copy_project(cls.tmp)
        cls.tg = FakeTelegram()
        # No --telegram flag: the two settings alone must turn alerts on (as on Render).
        cls.sim = Simulator(cls.tmp, {"ECHOBIN_TELEGRAM_BOT_TOKEN": "123:fake-token",
                                      "ECHOBIN_TELEGRAM_CHAT_ID": CHAT,
                                      "ECHOBIN_TELEGRAM_API_BASE": cls.tg.url})

    @classmethod
    def tearDownClass(cls):
        cls.sim.stop()
        cls.tg.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def full_alerts(self):
        return [p for p in self.tg.sent() if "BIN FULLNESS ALERT" in p["text"]]

    def test_scenarios(self):
        sim, tg = self.sim, self.tg
        self.assertTrue(sim.get("/api/status")["telegram"], sim.output())

        # A: 50% -> nothing
        r = sim.levels(plastic=50, glass=10, metal=10, paper=10, reject=10)
        time.sleep(1)
        self.assertEqual(r["alerts"], [])
        self.assertEqual(tg.sent(), [], "A: no message at 50%")

        # 79% -> still nothing
        sim.levels(plastic=79)
        time.sleep(1)
        self.assertEqual(tg.sent(), [], "79%: no message")

        # B: exactly the threshold -> one FULL alert
        r = sim.levels(plastic=80)
        self.assertEqual(r["alerts"], [{"bin": "plastic", "percent": 80}])
        self.assertTrue(wait_for(lambda: len(self.full_alerts()) == 1), "B: one alert at 80%")
        msg = self.full_alerts()[0]
        self.assertEqual(msg["chat_id"], CHAT)
        for part in ("3RHYTHM", "Bin: Plastic", "Current Fullness: 80%", "Status: HIGH PRIORITY",
                     "requires attention", "Recommended Action: Arrange bin emptying.", "Time: "):
            self.assertIn(part, msg["text"])
        self.assertIn("ack:plastic", msg["reply_markup"])          # "I'm on it" button

        # C: 85% and 95% -> no duplicate (reminder only after ECHOBIN_REMIND_MINUTES)
        self.assertEqual(sim.levels(plastic=85)["alerts"], [])
        self.assertEqual(sim.levels(plastic=95)["alerts"], [])
        time.sleep(1.5)
        self.assertEqual(len(tg.sent()), 1, "C: no duplicate alert")

        # F (part 1): commands and the button, while the bin is full
        tg.push({"message": {"chat": {"id": int(CHAT)}, "text": "/status"}})
        self.assertTrue(wait_for(lambda: any("Plastic: 95%" in p["text"] for p in tg.sent())),
                        "F: /status answers with the current level")
        tg.push({"message": {"chat": {"id": int(CHAT)}, "text": "/help"}})
        self.assertTrue(wait_for(lambda: any("/status shows" in p["text"] for p in tg.sent())))
        tg.push({"message": {"chat": {"id": 42}, "text": "/id"}})
        self.assertTrue(wait_for(lambda: any("chat's id is 42" in p["text"] for p in tg.sent())))
        tg.push({"callback_query": {"id": "cb1", "data": "ack:plastic",
                                    "from": {"first_name": "Aina"},
                                    "message": {"message_id": 101, "chat": {"id": int(CHAT)}}}})
        self.assertTrue(wait_for(lambda: any("Aina is emptying the PLASTIC bin" in p["text"]
                                             for p in tg.sent())), "F: I'm on it works")
        self.assertTrue(tg.sent("answerCallbackQuery"))
        self.assertTrue(tg.sent("editMessageReplyMarkup"))
        log = self.tmp / "sim_demo" / "SIMULATED_DATA" / "telegram_alerts.csv"
        self.assertTrue(wait_for(lambda: log.exists() and "ACK" in log.read_text()))

        # D: emptied -> EMPTIED message, state reset
        before = len(self.full_alerts())
        sim.levels(plastic=20)
        self.assertTrue(wait_for(lambda: any("PLASTIC bin was emptied by Aina" in p["text"]
                                             for p in tg.sent())), "D: emptied message")

        # E: fills up again -> a NEW alert
        r = sim.levels(plastic=85)
        self.assertEqual(r["alerts"], [{"bin": "plastic", "percent": 85}])
        self.assertTrue(wait_for(lambda: len(self.full_alerts()) == before + 1), "E: new alert")
        self.assertIn("Current Fullness: 85%", self.full_alerts()[-1]["text"])

        # The bot's log (read by the dashboard's Alerts page) has real delivery results.
        log = self.tmp / "sim_demo" / "SIMULATED_DATA" / "telegram_alerts.csv"
        self.assertTrue(wait_for(lambda: log.exists() and log.read_text().count("FULL") == 2))
        with open(log, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r["kind"] for r in rows], ["FULL", "ACK", "EMPTIED", "FULL"])
        self.assertTrue(all(r["delivered"] == "1" for r in rows))

        # F (part 2): the website dashboard's link copies the bot's log, marked as sent.
        sys.path.insert(0, str(ROOT / "dashboard"))
        import sim_link
        out = self.tmp / "dash"
        status = sim_link.sync(sim.url, out)
        self.assertTrue(status["ok"] and status["telegram"], status)
        with open(out / "telegram_alerts.csv", newline="", encoding="utf-8") as f:
            dash = list(csv.DictReader(f))
        self.assertEqual([r["kind"] for r in dash], ["FULL", "ACK", "EMPTIED", "FULL"])
        self.assertEqual({r["source"] for r in dash}, {sim_link.BOT_ALERT_SOURCE})

        # G: the shared database travels too: alert lifecycle, delivery results, heartbeats
        import sqlite3
        conn = sqlite3.connect(out / "echobin.db")
        try:
            self.assertEqual(conn.execute("SELECT status, worker FROM alerts ORDER BY id").fetchall(),
                             [("resolved", "Aina"), ("new", None)])
            self.assertEqual(conn.execute("SELECT DISTINCT status FROM notifications").fetchall(),
                             [("sent",)])
            self.assertTrue(conn.execute("SELECT 1 FROM heartbeats WHERE component='telegram' "
                                         "AND state='ok'").fetchone())
        finally:
            conn.close()
        self.assertTrue(status["shared_services"])

        # H: the admin endpoint is closed without ECHOBIN_ADMIN_API_KEY
        req = urllib.request.Request(sim.url + "/api/admin/alert", method="POST",
                                     data=json.dumps({"alert_id": 2, "action": "resolve"}).encode())
        with self.assertRaises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(err.exception.code, 403)


class TelegramOffWithoutSettings(unittest.TestCase):
    def test_off(self):
        tmp = Path(tempfile.mkdtemp(prefix="3rhythm_tg_off_"))
        try:
            copy_project(tmp)
            sim = Simulator(tmp, {})
            try:
                self.assertFalse(sim.get("/api/status")["telegram"])
                r = sim.levels(glass=90)        # page still shows the simulated alert
                self.assertEqual(r["alerts"], [{"bin": "glass", "percent": 90}])
                self.assertTrue(wait_for(lambda: "Telegram is OFF" in sim.output()))
            finally:
                sim.stop()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class AdminActionsFromTheDashboard(unittest.TestCase):
    def test_resolve_through_the_simulator(self):
        tmp = Path(tempfile.mkdtemp(prefix="3rhythm_admin_"))
        try:
            copy_project(tmp)
            sim = Simulator(tmp, {"ECHOBIN_ADMIN_API_KEY": "s3cret"})
            try:
                sim.levels(paper=92)
                sys.path.insert(0, str(ROOT / "dashboard"))
                import sim_link
                with unittest.mock.patch.dict(os.environ, {"ECHOBIN_ADMIN_API_KEY": "wrong"}):
                    self.assertEqual(sim_link.admin_action(sim.url, 1, "resolve", "Lissa")[0], False)
                with unittest.mock.patch.dict(os.environ, {"ECHOBIN_ADMIN_API_KEY": "s3cret"}):
                    ok, msg = sim_link.admin_action(sim.url, 1, "start", "Lissa")
                    self.assertTrue(ok, msg)
                    ok, msg = sim_link.admin_action(sim.url, 1, "resolve", "Lissa")
                    self.assertTrue(ok, msg)
                out = tmp / "dash"
                self.assertTrue(sim_link.sync(sim.url, out)["admin_actions"])
                import sqlite3
                conn = sqlite3.connect(out / "echobin.db")
                try:
                    self.assertEqual(conn.execute("SELECT status, resolved_by FROM alerts").fetchone(),
                                     ("resolved", "Lissa"))
                    # Telegram is off on this simulator: nothing is marked as sent
                    self.assertEqual({r[0] for r in conn.execute("SELECT status FROM notifications")},
                                     {"not_configured"})
                finally:
                    conn.close()
            finally:
                sim.stop()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class NotifierUnit(unittest.TestCase):
    """The bot on its own, with a fake clock: reminders, errors and retries."""

    def setUp(self):
        sys.path.insert(0, str(ROOT))
        from echobin_telegram import WorkerNotifier
        self.tg = FakeTelegram()
        self.now = [1_000_000.0]
        self.tmp = Path(tempfile.mkdtemp(prefix="3rhythm_tg_unit_"))
        self.n = WorkerNotifier("123:fake", CHAT, remind_minutes=30, api_base=self.tg.url,
                                log_file=str(self.tmp / "log.csv"), clock=lambda: self.now[0])

    def tearDown(self):
        self.tg.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_reminder_follows_cooldown(self):
        n = self.n
        self.assertEqual(n.update("metal", 80), "FULL")
        self.now[0] += 29 * 60
        self.assertIsNone(n.update("metal", 95))            # inside the 30 min cooldown
        self.now[0] += 60
        self.assertEqual(n.update("metal", 95), "REMINDER")  # after 30 min
        self.assertIsNone(n.update("metal", 50))             # 50% is not emptied yet
        self.assertEqual(n.update("metal", 30), "EMPTIED")   # 30% or less resets
        self.assertEqual(n.update("metal", 80), "FULL")
        n.flush()
        texts = [p["text"] for p in self.tg.sent()]
        self.assertEqual(len(texts), 4)
        self.assertIn("REMINDER: BIN STILL FULL", texts[1])
        self.assertIn("full for 30 min", texts[1])

    def test_refusal_is_logged_not_retried(self):
        self.tg.fail_next = [(400, {"ok": False, "error_code": 400,
                                    "description": "Bad Request: chat not found"})]
        self.n.update("paper", 90)
        self.n.flush()
        self.assertEqual(len(self.tg.sent()), 1)             # a wrong chat id is not retried
        with open(self.tmp / "log.csv", newline="", encoding="utf-8") as f:
            self.assertEqual(list(csv.DictReader(f))[0]["delivered"], "0")

    def test_rate_limit_is_retried(self):
        self.tg.fail_next = [(429, {"ok": False, "error_code": 429, "description": "Too Many",
                                    "parameters": {"retry_after": 1}})]
        self.n.update("glass", 85)
        self.n.flush()
        self.assertEqual(len(self.tg.sent()), 2)             # tried again after retry_after
        with open(self.tmp / "log.csv", newline="", encoding="utf-8") as f:
            self.assertEqual(list(csv.DictReader(f))[0]["delivered"], "1")

    def test_telegram_unreachable(self):
        self.n.api_base = "http://127.0.0.1:9"                # nothing listens there
        import echobin_telegram
        old, echobin_telegram.SEND_ATTEMPTS = echobin_telegram.SEND_ATTEMPTS, 1
        try:
            self.n.update("reject", 90)
            self.n.flush()
        finally:
            echobin_telegram.SEND_ATTEMPTS = old
        self.assertIn("could not reach Telegram", self.n.last_error)
        self.assertNotIn("fake", self.n.last_error)          # the token is never printed


if __name__ == "__main__":
    unittest.main(verbosity=2)
