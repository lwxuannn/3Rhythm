"""
Tests for the shared services (echobin_core) and the pages that use them.
Run from the repo root:

    python -m unittest discover tests

Temporary folders only. Telegram is faked; no credentials are needed and nothing is sent.
"""
import csv
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "dashboard")]

from echobin_core import health, metrics, reports, services, store as store_mod  # noqa: E402
from echobin_core.alerts import AlertEngine  # noqa: E402
from echobin_core.config import settings  # noqa: E402


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.clock = Clock()
        self.store = store_mod.Store(self.dir / "echobin.db", clock=self.clock)
        self.addCleanup(self.store.close)
        self.engine = AlertEngine(self.store, channel_enabled=True)

    def level(self, bin_name, pct):
        d = services.record_level(self.store, bin_name, pct, 100, engine=self.engine)
        return d[0] if d else None

    def alerts(self):
        return self.store.read("SELECT id, bin, status, reminders FROM alerts ORDER BY id")

    def notes(self):
        return [r[0] for r in self.store.read("SELECT kind FROM notifications ORDER BY id")]


# ------------------------------------------------------------- A: alerts
class AlertLifecycle(Base):
    def test_below_at_above_threshold(self):
        self.assertIsNone(self.level("glass", 50))
        self.assertIsNone(self.level("glass", settings.alert_percent - 1))
        self.assertEqual(self.level("glass", settings.alert_percent), "FULL")   # exactly 80
        self.assertIsNone(self.level("glass", 90))                              # no duplicate
        self.assertIsNone(self.level("glass", 99))
        self.assertEqual(self.notes(), ["FULL"])
        self.assertEqual(self.alerts()[0][2], "new")

    def test_emptied_resets_and_new_alert_opens(self):
        self.level("metal", 85)
        self.assertIsNone(self.level("metal", 50))            # partly emptied: still open
        self.assertEqual(self.level("metal", 20), "EMPTIED")
        self.assertEqual(self.alerts()[0][2], "resolved")
        self.assertEqual(self.level("metal", 82), "FULL")     # a new alert after refilling
        self.assertEqual([a[2] for a in self.alerts()], ["resolved", "new"])
        done = self.store.read("SELECT bin, method, percent_before, percent_after FROM collections")
        self.assertEqual(done, [("metal", "sensor", 50, 20)])

    def test_reminder_and_acknowledge_pause(self):
        self.level("paper", 85)
        self.clock.t += settings.remind_minutes * 60
        self.assertEqual(self.level("paper", 86), "REMINDER")
        alert_id = self.alerts()[0][0]
        ok, _ = self.engine.acknowledge(alert_id, "Lissa")
        self.assertTrue(ok)
        self.clock.t += settings.remind_minutes * 60          # still inside the ack pause
        self.assertIsNone(self.level("paper", 87))
        self.assertFalse(self.engine.acknowledge(alert_id, "Lissa")[0])   # only once

    def test_full_lifecycle_and_manual_resolve(self):
        self.level("plastic", 90)
        alert_id = self.alerts()[0][0]
        self.assertTrue(self.engine.acknowledge(alert_id, "Admin")[0])
        self.assertTrue(self.engine.start_emptying(alert_id, "Aina")[0])
        self.assertEqual(self.engine.start_emptying(alert_id, "Ben"),
                         (False, "Aina is already on it."))
        self.assertTrue(self.engine.resolve(alert_id, "Admin")[0])
        self.assertEqual(self.alerts()[0][2], "resolved")
        self.assertEqual(self.notes(), ["FULL", "ACK", "RESOLVED"])
        # still 90%: marking it emptied by hand must not open a new alert straight away
        self.assertIsNone(self.level("plastic", 90))
        self.assertIsNone(self.level("plastic", 10))
        self.assertEqual(self.level("plastic", 85), "FULL")

    def test_critical_severity_without_extra_message(self):
        self.level("reject", 85)
        self.level("reject", settings.critical_percent)
        sev = self.store.read("SELECT severity FROM alerts")[0][0]
        self.assertEqual(sev, "CRITICAL")
        self.assertEqual(self.notes(), ["FULL"])

    def test_without_telegram_nothing_claims_delivery(self):
        engine = AlertEngine(self.store, channel_enabled=False)
        services.record_level(self.store, "glass", 95, 60, engine=engine)
        self.assertEqual(self.store.read("SELECT status FROM notifications")[0][0],
                         "not_configured")

    def test_stale_pending_messages_expire(self):
        engine = AlertEngine(self.store, channel_enabled=None)     # e.g. queued by the dashboard
        services.record_level(self.store, "glass", 95, 60, engine=engine)
        self.clock.t += settings.notify_max_age_s + 1
        self.assertEqual(self.engine.expire_old(), 1)
        self.assertEqual(self.store.read("SELECT status FROM notifications")[0][0], "expired")

    def test_unknown_alert(self):
        self.assertEqual(self.engine.resolve(999, "x"), (False, "That alert does not exist."))


class TelegramDelivery(Base):
    def notifier(self, reply):
        from echobin_telegram import WorkerNotifier
        n = WorkerNotifier("123:fake", "-100", store=self.store, clock=self.clock,
                           log_file=str(self.dir / "log.csv"))
        patch = mock.patch.object(n, "_api", return_value=reply)
        self.api = patch.start()
        self.addCleanup(patch.stop)
        return n

    def test_sent_message_records_message_id_and_alert_id(self):
        n = self.notifier({"ok": True, "result": {"message_id": 77}})
        services.record_level(self.store, "glass", 88, 60, engine=n.engine)
        n.flush()
        status, mid = self.store.read("SELECT status, message_id FROM notifications")[0]
        self.assertEqual((status, mid), ("sent", 77))
        text = self.api.call_args[0][1]["text"]
        for part in ("Bin: Glass", "Current Fullness: 88%", "Status: HIGH PRIORITY",
                     "Alert ID: #1", "Recommended Action", "Time: "):
            self.assertIn(part, text)
        beat = self.store.read("SELECT state FROM heartbeats WHERE component='telegram'")
        self.assertEqual(beat[0][0], "ok")

    def test_refused_message_is_failed_with_reason(self):
        n = self.notifier({"ok": False, "error_code": 400, "description": "chat not found"})
        services.record_level(self.store, "glass", 88, 60, engine=n.engine)
        n.flush()
        status, error = self.store.read("SELECT status, error FROM notifications")[0]
        self.assertEqual(status, "failed")
        self.assertIn("chat not found", error)
        self.assertNotIn("123:fake", error)                  # the token never leaks

    def test_button_press_starts_emptying(self):
        n = self.notifier({"ok": True, "result": {"message_id": 5}})
        services.record_level(self.store, "metal", 90, 60, engine=n.engine)
        n.flush()
        n.handle_callback({"id": "c", "data": "ack:metal:1", "from": {"first_name": "Aina"},
                           "message": {"message_id": 5, "chat": {"id": -100}}})
        n.flush()
        self.assertEqual(self.store.read("SELECT status, worker FROM alerts")[0],
                         ("in_progress", "Aina"))
        sent = [c[0][1].get("text", "") for c in self.api.call_args_list if c[0][0] == "sendMessage"]
        self.assertIn("👷 Aina is emptying the METAL bin.", sent)

    def test_report_text_uses_stored_data(self):
        services.record_detection(self.store, "glass", 0.9, "glass", source="test")
        services.record_detection(self.store, "metal", 0.2, "reject", source="test")
        with self.store.tx() as conn:
            text = reports.text(conn, "daily",
                                now=__import__("datetime").datetime.fromtimestamp(self.clock.t + 60))
        self.assertIn("Total detections: 2", text)
        self.assertIn("Glass: 1", text)
        self.assertIn("Rejected: 1", text)


# ------------------------------------------------------- C: classification
class Classification(Base):
    def test_valid_and_low_confidence(self):
        uid = services.record_detection(self.store, "glass", 0.92, "glass", source="test",
                                        probs={"glass": 0.92, "metal": 0.08})
        low = services.record_detection(self.store, "paper", 0.45, "paper", source="test")
        rows = dict(self.store.read("SELECT uid, needs_review FROM detections"))
        self.assertEqual((rows[uid], rows[low]), (0, 1))     # 45% < 60% review level
        kinds = [r[0] for r in self.store.read(
            "SELECT kind FROM events WHERE detection_uid=? ORDER BY id", (uid,))]
        self.assertEqual(kinds, ["audio_captured", "classified", "sort_command", "stored"])

    def test_missing_or_invalid_output_is_refused(self):
        for bad in ((None, 0.5), ("glass", None), ("glass", 1.5)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                services.record_detection(self.store, bad[0], bad[1], "glass", source="test")
        self.assertEqual(self.store.read("SELECT COUNT(*) FROM detections")[0][0], 0)

    def test_correction_keeps_the_original_guess(self):
        services.record_detection(self.store, "glass", 0.7, "glass", source="test")
        det_id = self.store.read("SELECT id FROM detections")[0][0]
        self.assertEqual(services.review(self.store, det_id, "corrected", "metal", by="L"),
                         "corrected")
        self.assertEqual(self.store.read("SELECT predicted, true_label, review_status "
                                         "FROM detections")[0], ("glass", "metal", "corrected"))
        services.review(self.store, det_id, "confirmed")
        self.assertEqual(self.store.read("SELECT true_label FROM detections")[0][0], "glass")
        log = self.store.read("SELECT old_label, new_label, status FROM review_log ORDER BY id")
        self.assertEqual(log, [(None, "metal", "corrected"), ("metal", "glass", "confirmed")])

    def test_metrics_from_verified_only(self):
        pairs = [("glass", "glass")] * 6 + [("metal", "glass")] * 2 + [("paper", "paper")] * 2
        m = metrics.evaluate(pairs)
        self.assertEqual((m["n"], m["correct"]), (10, 8))
        self.assertAlmostEqual(m["accuracy"], 0.8)
        self.assertAlmostEqual(m["per_class"]["glass"]["recall"], 0.75)
        self.assertAlmostEqual(m["per_class"]["glass"]["precision"], 1.0)
        self.assertEqual(m["per_class"]["metal"]["precision"], 0.0)
        self.assertEqual(m["common_mistakes"][0], ("glass", "metal", 2))
        self.assertTrue(m["enough"])
        self.assertFalse(metrics.evaluate(pairs[:3])["enough"])
        self.assertIsNone(metrics.evaluate([])["accuracy"])

    def test_unreviewed_and_ambiguous_never_count(self):
        for _ in range(3):
            services.record_detection(self.store, "glass", 0.9, "glass", source="test")
        services.review(self.store, 1, "confirmed")
        services.review(self.store, 2, "ambiguous")
        with self.store.tx() as conn:
            m = metrics.from_db(conn)
        self.assertEqual(m["n"], 1)


# ------------------------------------------------------------- D: health
class Health(unittest.TestCase):
    def beat(self, component, age, state="ok"):
        return {"component": component, "state": state, "detail": "", "error": "boom",
                "last_seen_epoch": 1000 - age}

    def status(self, rows, name, mode="hardware"):
        return {c["component"]: c["status"] for c in health.overview(rows, 1000, mode)}[name]

    def test_valid_stale_missing_failed(self):
        host = self.beat("host", 5)
        self.assertEqual(self.status([host, self.beat("esp32", 5)], "esp32"), "online")
        self.assertEqual(self.status([host, self.beat("esp32", settings.esp32_timeout_s + 1)],
                                     "esp32"), "stale")
        self.assertEqual(self.status([host, self.beat("esp32", settings.esp32_timeout_s * 4)],
                                     "esp32"), "offline")
        self.assertEqual(self.status([host], "esp32"), "unknown")
        self.assertEqual(self.status([host, self.beat("classifier", 5, "error")], "classifier"),
                         "error")

    def test_event_component_follows_its_program(self):
        rows = [self.beat("host", settings.service_timeout_s * 5), self.beat("classifier", 1)]
        self.assertEqual(self.status(rows, "classifier"), "offline")

    def test_simulator_has_no_esp32(self):
        self.assertEqual(self.status([self.beat("simulator", 1)], "esp32", "simulator"), "na")
        self.assertEqual(self.status([self.beat("telegram", 1, "off")], "telegram"), "na")

    def test_heartbeat_keeps_last_error(self):
        clock = Clock()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            s = store_mod.Store(Path(tmp) / "e.db", clock=clock)
            services.report_error(s, "classifier", "model missing")
            row = s.read("SELECT state, error FROM heartbeats")[0]
            self.assertEqual(row, ("error", "model missing"))
            self.assertEqual(s.read("SELECT kind, source FROM events")[0], ("error", "classifier"))
            s.close()


# ---------------------------------------------------- E: database integrity
V1 = """
CREATE TABLE detections(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
  predicted TEXT NOT NULL, confidence REAL NOT NULL, sent_to_bin TEXT NOT NULL,
  true_label TEXT, reviewed_at TEXT);
CREATE TABLE bin_levels(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
  kind TEXT NOT NULL, bin TEXT NOT NULL, percent INTEGER NOT NULL, distance_mm INTEGER NOT NULL);
CREATE TABLE import_state(source TEXT PRIMARY KEY, rows_imported INTEGER NOT NULL,
  fingerprint TEXT NOT NULL);
INSERT INTO detections(ts, predicted, confidence, sent_to_bin, true_label)
  VALUES('2026-12-01 10:00:00', 'glass', 0.9, 'glass', 'metal');
INSERT INTO bin_levels(ts, kind, bin, percent, distance_mm)
  VALUES('2026-12-01 10:00:00', 'LEVEL', 'glass', 40, 200);
"""


class Database(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_old_database_is_upgraded_with_backup(self):
        path = self.dir / "echobin.db"
        old = sqlite3.connect(path)
        old.executescript(V1)
        old.close()
        conn = store_mod.connect(path)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT predicted, true_label FROM detections").fetchall(),
                         [("glass", "metal")])                       # rows kept
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],
                         store_mod.SCHEMA_VERSION)
        backups = list(self.dir.glob("echobin.db.backup-v1-*.db"))
        self.assertEqual(len(backups), 1)
        b = sqlite3.connect(backups[0])
        self.assertEqual(b.execute("SELECT COUNT(*) FROM detections").fetchone()[0], 1)
        b.close()
        conn.close()
        conn2 = store_mod.connect(path)                              # second start: no-op
        conn2.close()
        self.assertEqual(len(list(self.dir.glob("echobin.db.backup-*"))), 1)

    def test_failed_transaction_rolls_back(self):
        s = store_mod.Store(self.dir / "echobin.db")
        self.addCleanup(s.close)
        with self.assertRaises(RuntimeError):
            with s.tx() as conn:
                conn.execute("INSERT INTO events(ts, kind) VALUES('x', 'y')")
                raise RuntimeError("boom")
        self.assertEqual(s.read("SELECT COUNT(*) FROM events")[0][0], 0)

    def test_csv_import_skips_rows_already_written_by_the_host(self):
        import echobin_db as db
        s = store_mod.Store(self.dir / "echobin.db")
        uid = services.record_detection(s, "glass", 0.9, "glass", source="hardware",
                                        ts="2026-12-01 10:00:00")
        s.close()
        det = self.dir / "detections.csv"
        with open(det, "w", newline="") as f:
            csv.writer(f).writerows([["time", "predicted", "confidence", "sent_to_bin", "uid"],
                                     ["2026-12-01 10:00:00", "glass", "0.900", "glass", uid],
                                     ["2026-12-01 10:01:00", "paper", "0.500", "paper"]])
        conn = db.connect(self.dir / "echobin.db")
        self.addCleanup(conn.close)
        self.assertEqual(db.sync(conn, det, self.dir / "none.csv")[0], 1)   # only the new row
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0], 2)
        self.assertEqual(db.sync(conn, det, self.dir / "none.csv"), (0, 0))

    def test_bad_settings_fall_back(self):
        from echobin_core import config
        with mock.patch.dict(os.environ, {"ECHOBIN_ALERT_PERCENT": "abc",
                                          "ECHOBIN_EMPTIED_PERCENT": "95"}):
            s = config.Settings()
        self.assertEqual((s.alert_percent, s.emptied_percent), (80, 30))


# ------------------------------------------------- host telemetry handling
class HostTelemetry(Base):
    def receiver(self):
        import echobin_host
        from echobin_telegram import WorkerNotifier
        rx = object.__new__(echobin_host.TelemetryReceiver)      # no UDP socket needed
        rx.store = self.store
        rx.notifier = WorkerNotifier(store=self.store, clock=self.clock)
        rx.esp32_beat = echobin_host.Beat(self.store, "esp32", "test")
        rx.last_stored = {}
        return rx

    def test_levels_alerts_and_sort_confirmation(self):
        rx = self.receiver()
        rx.handle("LEVEL glass 40 200")
        rx.handle("LEVEL glass 40 200")                 # same minute, same value: not stored
        rx.handle("LEVEL nonsense 40 200")              # unknown bin: ignored
        rx.handle("LEVEL glass 85 70")
        self.assertEqual(self.store.read("SELECT COUNT(*) FROM bin_levels")[0][0], 2)
        self.assertEqual(self.store.read("SELECT status FROM alerts")[0][0], "new")
        self.assertEqual(self.store.read("SELECT status FROM notifications")[0][0],
                         "not_configured")
        uid = services.record_detection(self.store, "metal", 0.8, "metal", source="hardware")
        services.sort_sent(self.store, uid, True, "SORT metal")
        rx.handle("SORTED metal")
        self.assertEqual(self.store.read("SELECT sort_status FROM detections")[0][0], "confirmed")

    def test_unconfirmed_sort_is_flagged(self):
        uid = services.record_detection(self.store, "paper", 0.8, "paper", source="hardware")
        services.sort_sent(self.store, uid, True, "SORT paper")
        self.clock.t += settings.sort_confirm_s + 5
        self.assertEqual(services.expire_unconfirmed(self.store), [uid])
        self.assertEqual(self.store.read("SELECT state FROM heartbeats WHERE component='servo'")
                         [0][0], "error")


# --------------------------------------------- F: pages with the new data
class Pages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        s = store_mod.Store(self.dir / "echobin.db")
        engine = AlertEngine(s, channel_enabled=False)
        for i, (p, c) in enumerate([("glass", 0.9), ("metal", 0.3), ("paper", 0.55)]):
            uid = services.record_detection(s, p, c, p if c >= 0.4 else "reject", source="test",
                                            probs={p: c})
            services.sort_sent(s, uid, True, "SORT")
        services.review(s, 1, "corrected", "metal")
        for pct in (40, 85, 90, 10):
            services.record_level(s, "glass", pct, 100, engine=engine)
        services.record_level(s, "paper", 88, 100, engine=engine)
        services.heartbeat(s, "host", "ok", "running")
        services.report_error(s, "classifier", "test error")
        s.close()

    def open(self, page):
        from streamlit.testing.v1 import AppTest
        patch = mock.patch.dict(os.environ, {"ECHOBIN_DATA_DIR": str(self.dir),
                                             "ECHOBIN_ADMIN_PASSWORD": ""})
        patch.start()
        self.addCleanup(patch.stop)
        at = AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=30)
        at.session_state["signed_in"] = True
        at.session_state["live_mode"] = False
        at.run()
        at.switch_page(page).run()
        self.assertFalse(at.exception, at.exception)
        return at

    def test_every_admin_page_with_lifecycle_data(self):
        import router
        for entries in router.MENU.values():
            for page, _, _ in entries:
                with self.subTest(page=page):
                    self.open(page)

    def test_alert_actions_from_the_dashboard(self):
        at = self.open("app_pages/Alerts.py")
        open_id = next(b.key for b in at.button if b.key and b.key.startswith("start_"))
        at.button(open_id).click().run()
        self.assertFalse(at.exception, at.exception)
        conn = sqlite3.connect(self.dir / "echobin.db")
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT status FROM alerts WHERE bin='paper'").fetchone()[0],
                         "in_progress")
        # queued for the host's bot to send (this page never holds the bot token)
        self.assertEqual(conn.execute("SELECT kind, status FROM notifications ORDER BY id DESC "
                                      "LIMIT 1").fetchone(), ("ACK", "pending"))

    def test_system_page_shows_health(self):
        at = self.open("app_pages/System.py")
        text = " ".join(str(h.proto) for h in at.get("html"))
        self.assertIn("AI classifier", text)
        self.assertIn("Error", text)


if __name__ == "__main__":
    unittest.main()
