"""
Bin-full alert lifecycle and the notification outbox.

Every bin reading, from the ESP32 or from a simulator slider, goes through evaluate(). The
decision is made here, in the program that receives the reading (laptop host or simulator),
so alerts never depend on somebody having the dashboard open.

Lifecycle of one alert (one row in `alerts`):

    new ──► acknowledged ──► in_progress ──► resolved
      └──────────┴──────────────┴──────────────►┘

    new           the bin reached ALERT_PERCENT (80%): one FULL message
    acknowledged  an administrator saw it (dashboard); reminders pause for ACK_MINUTES
    in_progress   a worker is emptying it ("I'm on it" in Telegram, or assigned in the
                  dashboard); reminders pause for ACK_MINUTES
    resolved      the level dropped to EMPTIED_PERCENT (30%) or lower ("sensor"), or an
                  administrator marked it emptied

While an alert is open the bin cannot open another one, so a bin that keeps filling never
spams Telegram: it gets one REMINDER every REMIND_MINUTES (unless paused). Reaching
CRITICAL_PERCENT (95%) raises the alert's severity, shown in the next reminder. A bin becomes "armed" for a new alert
only after a reading at or below EMPTIED_PERCENT, so marking an alert resolved by hand while
the bin is still full does not immediately open a new one.

Messages are not sent from here. Each decision adds a row to `notifications` with status
"pending"; the Telegram bot (echobin_telegram.py) delivers pending rows and records the real
result ("sent" with Telegram's message id, or "failed" with the reason). If no bot runs in
this program the row says "not_configured", so nothing ever claims a message was delivered.
"""

from echobin_core import store as store_mod
from echobin_core.config import settings as default_settings

OPEN = ("new", "acknowledged", "in_progress")
STATUS_LABELS = {"new": "New", "acknowledged": "Acknowledged",
                 "in_progress": "Emptying in progress", "resolved": "Resolved"}


class AlertEngine:
    def __init__(self, store, channel_enabled=None, clock=None, settings=None):
        """store: echobin_core.store.Store. channel_enabled: True when this program runs the
        Telegram bot, False when it knows no bot runs here, None when it cannot know (the
        dashboard: the bot of the host or simulator may pick the message up)."""
        self.store = store
        self.channel_enabled = channel_enabled
        self.clock = clock or store.clock
        self.s = settings or default_settings

    # ---------------------------------------------------------------- helpers
    def _ts(self):
        return store_mod.now_ts(self.clock)

    def _notify(self, conn, kind, alert_id, bin_name, percent, severity="", by="", body=""):
        status = {True: "pending", False: "not_configured", None: "pending"}[self.channel_enabled]
        cur = conn.execute(
            "INSERT INTO notifications(ts, epoch, alert_id, kind, bin, percent, severity, "
            "by_user, status, body) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (self._ts(), self.clock(), alert_id, kind, bin_name, percent, severity, by,
             status, body))
        return cur.lastrowid

    @staticmethod
    def _row(conn, sql, params):
        cur = conn.execute(sql, params)
        row = cur.fetchone()
        if row is None:
            return None
        return dict(zip([d[0] for d in cur.description], row))

    def open_alert(self, conn, bin_name):
        return self._row(conn, "SELECT * FROM alerts WHERE bin = ? AND status IN "
                               "('new','acknowledged','in_progress') ORDER BY id DESC LIMIT 1",
                         (bin_name,))

    def get(self, alert_id):
        with self.store.tx() as conn:
            return self._row(conn, "SELECT * FROM alerts WHERE id = ?", (alert_id,))

    # ---------------------------------------------------------------- readings
    def evaluate(self, bin_name, percent, conn=None):
        """Feed every reading here. Returns (kind, alert_id) for the message it queued
        ("FULL", "REMINDER", "EMPTIED") or None. `conn`: an open transaction
        to join (services.record_level), else one is opened."""
        if conn is None:
            with self.store.tx() as c:
                return self.evaluate(bin_name, percent, c)
        now, ts, s = self.clock(), self._ts(), self.s
        state = self._row(conn, "SELECT * FROM bin_state WHERE bin = ?", (bin_name,))
        armed = True if state is None else bool(state["armed"])
        prev = None if state is None else state["percent"]
        alert = self.open_alert(conn, bin_name)
        result = None

        if percent <= s.emptied_percent:
            armed = True
            if alert:
                conn.execute(
                    "UPDATE alerts SET status='resolved', resolved_ts=?, resolved_by='sensor', "
                    "resolved_percent=?, last_percent=? WHERE id=?",
                    (ts, percent, percent, alert["id"]))
                self._collection(conn, bin_name, alert, prev, percent, "sensor", ts)
                self._notify(conn, "EMPTIED", alert["id"], bin_name, percent,
                             alert["severity"], alert["worker"] or "")
                result = ("EMPTIED", alert["id"])
            elif prev is not None and prev - percent >= s.emptying_drop_points:
                self._collection(conn, bin_name, None, prev, percent, "sensor", ts)
        elif percent >= s.alert_percent:
            if alert is None and armed:
                severity = s.severity(percent)
                cur = conn.execute(
                    "INSERT INTO alerts(bin, status, severity, opened_ts, opened_epoch, "
                    "opened_percent, peak_percent, last_percent, last_notified_epoch) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (bin_name, "new", severity, ts, now, percent, percent, percent, now))
                armed = False
                self._notify(conn, "FULL", cur.lastrowid, bin_name, percent, severity)
                result = ("FULL", cur.lastrowid)
            elif alert is not None:
                peak = max(alert["peak_percent"], percent)
                conn.execute("UPDATE alerts SET last_percent=?, peak_percent=? WHERE id=?",
                             (percent, peak, alert["id"]))
                if alert["severity"] != "CRITICAL" and percent >= s.critical_percent:
                    # recorded, and shown in the next reminder; no extra message (no spam)
                    conn.execute("UPDATE alerts SET severity='CRITICAL' WHERE id=?", (alert["id"],))
                    alert["severity"] = "CRITICAL"
                if (now - alert["last_notified_epoch"] >= s.remind_minutes * 60
                        and now >= alert["pause_until_epoch"]):
                    conn.execute("UPDATE alerts SET reminders = reminders + 1, "
                                 "last_notified_epoch=? WHERE id=?", (now, alert["id"]))
                    self._notify(conn, "REMINDER", alert["id"], bin_name, percent,
                                 alert["severity"], alert["worker"] or "")
                    result = ("REMINDER", alert["id"])
        elif alert is not None:
            conn.execute("UPDATE alerts SET last_percent=? WHERE id=?", (percent, alert["id"]))

        conn.execute(
            "INSERT INTO bin_state(bin, percent, ts, epoch, prev_percent, prev_ts, armed) "
            "VALUES(?,?,?,?,NULL,NULL,?) ON CONFLICT(bin) DO UPDATE SET "
            "prev_percent = CASE WHEN bin_state.percent != excluded.percent "
            "                    THEN bin_state.percent ELSE bin_state.prev_percent END, "
            "prev_ts = CASE WHEN bin_state.percent != excluded.percent "
            "               THEN bin_state.ts ELSE bin_state.prev_ts END, "
            "percent = excluded.percent, ts = excluded.ts, epoch = excluded.epoch, "
            "armed = excluded.armed",
            (bin_name, percent, ts, now, int(armed)))
        return result

    def _collection(self, conn, bin_name, alert, before, after, method, ts, worker=None):
        conn.execute(
            "INSERT INTO collections(bin, alert_id, started_ts, completed_ts, worker, "
            "percent_before, percent_after, method) VALUES(?,?,?,?,?,?,?,?)",
            (bin_name, alert["id"] if alert else None, alert["started_ts"] if alert else None,
             ts, worker or (alert["worker"] if alert and alert["worker"] else ""),
             before if before is not None else (alert["last_percent"] if alert else None),
             after, method))
        conn.execute("UPDATE bin_state SET last_emptied_ts=? WHERE bin=?", (ts, bin_name))

    # ------------------------------------------------------------ people act
    def acknowledge(self, alert_id, by):
        """An administrator saw the alert. Reminders pause for ACK_MINUTES."""
        return self._act(alert_id, by, "acknowledged")

    def start_emptying(self, alert_id, by, source="dashboard"):
        """A worker is emptying the bin (Telegram button or dashboard). Returns
        (changed, message) where message explains a refusal."""
        return self._act(alert_id, by, "in_progress", source)

    def resolve(self, alert_id, by):
        """Marked emptied by hand. The sensor still has to read <= EMPTIED_PERCENT before
        this bin can open a new alert."""
        return self._act(alert_id, by, "resolved")

    def _act(self, alert_id, by, target, source="dashboard"):
        by = (by or "").strip()[:60] or "Administrator"
        with self.store.tx() as conn:
            alert = self._row(conn, "SELECT * FROM alerts WHERE id = ?", (alert_id,))
            if alert is None:
                return False, "That alert does not exist."
            if alert["status"] == "resolved":
                return False, "That bin is already emptied."
            ts, now = self._ts(), self.clock()
            pause = now + self.s.ack_minutes * 60
            if target == "acknowledged":
                if alert["status"] != "new":
                    return False, f"Already {STATUS_LABELS[alert['status']].lower()}."
                conn.execute("UPDATE alerts SET status='acknowledged', acknowledged_ts=?, "
                             "acknowledged_by=?, pause_until_epoch=? WHERE id=?",
                             (ts, by, pause, alert_id))
                return True, "Acknowledged. Reminders are paused."
            if target == "in_progress":
                if alert["status"] == "in_progress":
                    return False, f"{alert['worker']} is already on it."
                conn.execute(
                    "UPDATE alerts SET status='in_progress', started_ts=?, worker=?, "
                    "acknowledged_ts=COALESCE(acknowledged_ts, ?), "
                    "acknowledged_by=COALESCE(acknowledged_by, ?), pause_until_epoch=?, "
                    "last_notified_epoch=? WHERE id=?",
                    (ts, by, ts, by, pause, now, alert_id))
                # The Telegram button already shows the worker in the group; a dashboard
                # assignment is announced so the workers know.
                self._notify(conn, "ACK", alert_id, alert["bin"], alert["last_percent"],
                             alert["severity"], by, body=source)
                return True, "Thanks! Reminders for this bin are paused."
            conn.execute("UPDATE alerts SET status='resolved', resolved_ts=?, resolved_by=?, "
                         "resolved_percent=last_percent WHERE id=?", (ts, by, alert_id))
            self._collection(conn, alert["bin"], alert, alert["last_percent"], None,
                             "manual", ts, worker=alert["worker"] or by)
            self._notify(conn, "RESOLVED", alert_id, alert["bin"], alert["last_percent"],
                         alert["severity"], by)
            return True, "Marked as emptied."

    # --------------------------------------------------------------- outbox
    def pending(self, limit=20):
        with self.store.tx() as conn:
            cur = conn.execute("SELECT * FROM notifications WHERE status='pending' "
                               "ORDER BY id LIMIT ?", (limit,))
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def mark(self, notification_id, status, error="", message_id=None, attempts=1):
        with self.store.tx() as conn:
            conn.execute(
                "UPDATE notifications SET status=?, error=?, message_id=?, "
                "attempts=attempts + ?, delivered_ts=? WHERE id=?",
                (status, error[:300], message_id, attempts,
                 self._ts() if status == "sent" else None, notification_id))

    def expire_old(self):
        """A pending message older than NOTIFY_MAX_AGE (default 60 min) is not sent any
        more: arriving that late it would mislead. Returns how many were expired."""
        limit = self.clock() - self.s.notify_max_age_s
        with self.store.tx() as conn:
            return conn.execute(
                "UPDATE notifications SET status='expired', error=? WHERE status='pending' "
                "AND epoch < ?", ("Not delivered in time: no Telegram bot was running", limit)
                ).rowcount

    def open_alerts(self):
        with self.store.tx() as conn:
            cur = conn.execute("SELECT * FROM alerts WHERE status IN "
                               "('new','acknowledged','in_progress') ORDER BY id")
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def levels(self):
        """{bin: (percent, epoch)} from bin_state."""
        return {b: (p, e) for b, p, e in self.store.read("SELECT bin, percent, epoch FROM bin_state")}


def queue_report(store, text, channel_enabled=True, clock=None):
    """Put a summary report in the outbox for the bot to send."""
    engine = AlertEngine(store, channel_enabled, clock)
    with store.tx() as conn:
        return engine._notify(conn, "REPORT", None, "", None, body=text)
