"""
Checks for the dashboard. Run from the repo root:

    python -m unittest discover dashboard/tests

They use temporary folders only and never contact Telegram or the simulator.
"""
import csv
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import alert_stats  # noqa: E402
import auth  # noqa: E402
import echobin_db as db  # noqa: E402
import router  # noqa: E402
import telemetry  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402

NO_ALERTS = {"failed": 0}
ADMIN_PAGES = [page for entries in router.MENU.values() for page, _, _ in entries]


def ts(minutes_ago):
    return (datetime.now() - timedelta(minutes=minutes_ago)).strftime(db.TS_FORMAT)


def write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([header, *rows])


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.files = [self.dir / "detections.csv", self.dir / "bin_levels.csv"]

    def fill(self, level_age=0):
        write(self.files[0], ["time", "predicted", "confidence", "sent_to_bin"], [
            [ts(130), "glass", 0.9, "glass"], [ts(10), "metal", 0.3, "reject"],
            [ts(5), "paper", 0.8, "paper"], [ts(1), "glass", 0.7, "glass"]])
        write(self.files[1], ["time", "type", "bin", "percent", "distance_mm"], [
            [ts(level_age), "LEVEL", "glass", 85, 70], [ts(level_age), "FULL", "glass", 85, 70],
            [ts(level_age), "LEVEL", "metal", 20, 250]])

    def connect(self):
        conn = db.connect(self.dir / "echobin.db")
        self.addCleanup(conn.close)
        db.sync(conn, *self.files)
        return conn


class Database(Base):
    def test_empty(self):
        conn = self.connect()
        self.assertEqual(db.summary(conn)["total"], 0)
        self.assertIsNone(db.summary(conn)["verified_rate"])
        self.assertTrue(db.timeline(conn).empty)
        self.assertIsNone(db.next_to_review(conn))

    def test_import_twice_adds_nothing(self):
        self.fill()
        conn = self.connect()
        self.assertEqual(db.sync(conn, *self.files), (0, 0))
        self.assertEqual(db.summary(conn)["total"], 4)

    def test_filter_by_model_guess(self):
        self.fill()
        conn = self.connect()
        found = db.detections_by_ids(conn, db.recent_ids(conn, guess="glass"))
        self.assertEqual(list(found["predicted"]), ["glass", "glass"])

    def test_sorted_is_not_accuracy(self):
        self.fill()
        conn = self.connect()
        self.assertEqual(db.summary(conn)["sorted"], 3)
        self.assertIsNone(db.summary(conn)["verified_rate"])
        item = db.next_to_review(conn)
        db.save_reviews(conn, [(item["id"], "plastic")])          # the model said glass
        s = db.summary(conn)
        self.assertEqual((s["reviewed"], s["verified_rate"]), (1, 0.0))
        self.assertEqual(db.recent_ids(conn, show="Corrected items"), [item["id"]])
        db.save_reviews(conn, [(item["id"], None)])               # a review can be undone
        self.assertEqual(db.summary(conn)["reviewed"], 0)

    def test_quiet_hours_stay_on_the_time_axis(self):
        self.fill()
        tl = db.timeline(self.connect(), None, "5min")
        self.assertEqual(int(tl.to_numpy().sum()), 4)
        self.assertGreater(len(tl), 20)

    def test_review_ids_that_are_gone(self):
        self.fill()
        self.assertEqual(list(db.detections_by_ids(self.connect(), [999, 2])["id"]), [2])


class Telemetry(Base):
    def states(self, conn, source=None):
        return {n: (s, w) for n, s, w, _ in telemetry.components(conn, source, self.files)}

    def test_no_data_is_unknown_not_online(self):
        self.assertEqual(self.states(self.connect())["ESP32 controller"], ("", "Unknown"))

    def test_fresh_and_old_readings(self):
        self.fill()
        self.assertEqual(self.states(self.connect())["ESP32 controller"], ("ok", "Reporting"))

    def test_old_readings(self):
        self.fill(level_age=30)
        conn = self.connect()
        conn.execute("DELETE FROM detections WHERE ts > ?", (ts(6),))
        self.assertEqual(self.states(conn)["ESP32 controller"], ("warn", "Not heard from"))
        self.assertIn("silent", " ".join(t for _, t in telemetry.issues(conn, None, NO_ALERTS)))

    def test_simulator_never_shows_a_real_esp32(self):
        self.fill()
        src = {"ok": True, "sim_time": ts(0), "url": "x"}
        self.assertEqual(self.states(self.connect(), src)["ESP32 controller"], ("", "Simulated"))


class TelegramLog(Base):
    def test_log_written_by_the_bot_is_read_by_the_alerts_page(self):
        from echobin_telegram import WorkerNotifier
        log = self.dir / "telegram_alerts.csv"
        bot = WorkerNotifier(token="test", chat_id="1", log_file=str(log))
        with mock.patch.object(bot, "_api", return_value={"ok": True}):
            bot.update("glass", 85)
            bot.update("glass", 5)
            bot.flush()
        s = alert_stats.summary(alert_stats.load(log))
        self.assertEqual((s["full"], s["emptied"]), (1, 1))


class Pages(Base):
    def open(self, page=None, **state):
        env = {"ECHOBIN_DATA_DIR": str(self.dir), "ECHOBIN_ADMIN_PASSWORD": ""}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        at = AppTest.from_file(str(HERE / "app.py"), default_timeout=30)
        for key, value in state.items():
            at.session_state[key] = value
        at.run()
        if page:
            at.switch_page(page).run()
        self.assertFalse(at.exception, at.exception)
        return at

    def test_home_is_public(self):
        at = self.open()
        self.assertEqual(at.button("home_go").label, "Admin Login")

    def test_admin_pages_need_the_password(self):
        self.fill()
        for page in ADMIN_PAGES:
            with self.subTest(page):
                at = self.open(page)
                self.assertFalse(at.metric)
                self.assertEqual(at.text_input[0].label, "Admin password")
                self.assertNotIn(auth.DEFAULT_PASSWORD, str([m.value for m in at.markdown]))

    def test_wrong_then_right_password_then_log_out(self):
        at = self.open("app_pages/Login.py", live_mode=False)
        at.text_input[0].set_value("nope")
        at.button[1].click().run()
        self.assertTrue(at.error)
        self.assertNotIn("signed_in", at.session_state)
        at.text_input[0].set_value(auth.DEFAULT_PASSWORD)
        at.button[1].click().run()
        self.assertTrue(at.session_state["signed_in"])
        self.assertEqual(len(at.metric), 4)
        at.button("profile_logout").click().run()
        self.assertFalse(at.session_state["signed_in"])
        self.assertEqual(at.button("home_go").label, "Admin Login")

    def test_admin_pages_with_and_without_data_in_both_modes(self):
        for _ in range(2):
            for mode in ("Light", "Dark"):
                for page in ADMIN_PAGES:
                    with self.subTest(page=page, mode=mode):
                        self.open(page, signed_in=True, live_mode=False, appearance=mode)
            self.fill()                                           # second round: with data
        at = self.open("app_pages/Dashboard.py", signed_in=True, live_mode=False)
        self.assertIn("Glass (85%)", at.error[0].value)

    def test_review_is_saved_and_counted(self):
        self.fill()
        at = self.open(auth.REVIEW_PAGE, signed_in=True)
        answer = next(b for b in at.button if b.key.startswith("answer_glass_"))
        answer.click().run()
        self.assertFalse(at.exception, at.exception)
        at.switch_page(auth.DASHBOARD_PAGE).run()
        self.assertEqual(at.metric[3].value, "100.0%")


if __name__ == "__main__":
    unittest.main()
