"""
3Rhythm Telegram bot: tells the workers when a bin must be emptied.

It runs inside `python echobin_host.py live` (real sensors) and inside the 3Rhythm Simulator
(sim_demo/sim_server.py, simulated levels). The decisions (when a bin is full, when to remind,
when it counts as emptied) are made by the shared alert engine in echobin_core/alerts.py and
stored in echobin.db; this module only DELIVERS the messages the engine queued, records the
real result of each delivery, and listens for the workers' button presses and commands.

What the workers get in their Telegram group:
    FULL      a bin reached 80% or more: one alert with its alert id, severity and action
    REMINDER  the bin is still full after REMIND_MINUTES (default 30), repeated until emptied
    EMPTIED   the bin dropped to 30% or less: "thank you", and the bin can alert again
    RESOLVED  an administrator marked the bin emptied in the dashboard
FULL and REMINDER messages have an "I'm on it" button. When a worker presses it, the alert
becomes "emptying in progress", the group sees who is emptying the bin and reminders for that
bin pause for 60 minutes. Commands in the group: /status (every bin now), /report (today's
summary), /help. /id works in any chat (setup helper).

Setup (once):
    1. Telegram -> chat with @BotFather -> /newbot -> copy the token.
    2. Make a group with the workers, add your bot to it, send any message in the group.
    3. In the terminal:   set ECHOBIN_TELEGRAM_BOT_TOKEN=<token>
                          python echobin_telegram.py find-chat      (prints the group's chat id)
                          set ECHOBIN_TELEGRAM_CHAT_ID=<that id>    (a group id starts with -)
                          python echobin_telegram.py test           (a test message should arrive)
    Optional: set ECHOBIN_LOCATION=Block A, ground floor bin room
              set ECHOBIN_REMIND_MINUTES=30
              set ECHOBIN_DAILY_REPORT_HOUR=20      (daily summary at 8 pm)
    Thresholds and timeouts: echobin_core/config.py.

Never write the token in the code or upload it to GitHub.
"""
import copy
import csv
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from echobin_core import reports, services  # noqa: E402
from echobin_core.alerts import AlertEngine, queue_report  # noqa: E402
from echobin_core.config import BIN_ORDER, settings as SETTINGS  # noqa: E402
from echobin_core.store import Store  # noqa: E402

API_BASE = "https://api.telegram.org"
FULL_PERCENT = SETTINGS.alert_percent        # 80, same as FULL_ALERT_PERCENT in the firmware
EMPTIED_PERCENT = SETTINGS.emptied_percent   # 30: below this a full bin counts as emptied
STALE_SECONDS = 180        # a bin with no reading for this long is shown as "no data"
ALERT_LOG = "telegram_alerts.csv"
LOG_HEADER = ["time", "kind", "bin", "percent", "delivered", "by"]
ACK_MINUTES = SETTINGS.ack_minutes
MYT = timezone(timedelta(hours=8), "MYT")   # message times are Malaysia time, like the dashboard
SEND_ATTEMPTS = 3          # a message is tried this many times when Telegram is busy or offline
BUTTON_KINDS = ("FULL", "REMINDER")


class WorkerNotifier:
    def __init__(self, token=None, chat_id=None, location="", remind_minutes=None,
                 log_file=ALERT_LOG, api_base=API_BASE, clock=time.time, ack_minutes=None,
                 store=None):
        """store: the program's echobin_core Store (shared database). Without one, alerts are
        kept in memory only (tests, telegram_demo.py)."""
        self.token = token
        self.chat_id = str(chat_id) if chat_id else None
        self.location = location
        self.log_file = log_file
        self.api_base = api_base
        self.clock = clock
        s = copy.copy(SETTINGS)
        if remind_minutes not in (None, ""):
            s.remind_minutes = max(1.0, float(remind_minutes))
        if ack_minutes is not None:
            s.ack_minutes = max(0.0, float(ack_minutes))
        self.settings = s
        self.store = store or Store(":memory:", clock)
        self.engine = AlertEngine(self.store, channel_enabled=self.enabled, clock=clock,
                                  settings=s)
        self._wake = threading.Event()
        self._send_lock = threading.Lock()
        self._offset = None
        self._started = False
        self._report_day = None
        self.last_error = ""

    # ------------------------------------------------------------ setup
    @staticmethod
    def _clean(value):
        """Remove spaces, quotes and < > that people often paste around a setting."""
        value = (value or "").strip().strip("\"'<>").strip()
        return value or None

    @classmethod
    def from_env(cls, store=None):
        token = cls._clean(os.environ.get("ECHOBIN_TELEGRAM_BOT_TOKEN"))
        if token and token.lower().startswith("bot") and ":" in token:
            token = token[3:]                      # the "bot" belongs in the URL, not the token
        return cls(
            token=token,
            chat_id=cls._clean(os.environ.get("ECHOBIN_TELEGRAM_CHAT_ID")),
            location=os.environ.get("ECHOBIN_LOCATION", ""),
            remind_minutes=os.environ.get("ECHOBIN_REMIND_MINUTES") or None,
            store=store,
        )

    @property
    def enabled(self):
        return bool(self.token and self.chat_id)

    def _beat(self, state, detail="", error=""):
        try:
            services.heartbeat(self.store, "telegram", state, detail, error)
        except Exception as exc:                   # the bot keeps working without the database
            print(f"[Telegram] could not record its status ({type(exc).__name__}: {exc})")

    def start(self):
        """Start the sender and the /status listener as background threads."""
        if not self.enabled:
            self._beat("off", "Not configured: set ECHOBIN_TELEGRAM_BOT_TOKEN and "
                              "ECHOBIN_TELEGRAM_CHAT_ID. Alerts are recorded, not sent.")
            print("Telegram not configured; set ECHOBIN_TELEGRAM_BOT_TOKEN and "
                  "ECHOBIN_TELEGRAM_CHAT_ID to notify the workers.")
            return
        if self._started:
            return
        self._started = True
        self._beat("ok", "Configured; waiting for the first contact with Telegram")
        threading.Thread(target=self._sender_loop, daemon=True, name="tg-sender").start()
        threading.Thread(target=self._listen_loop, daemon=True, name="tg-listener").start()
        print("Telegram worker alerts on. Bins at or above "
              f"{self.settings.alert_percent}% notify the group; /status works in the group.")

    def wake(self):
        """New messages are waiting in the outbox: send them now."""
        self._wake.set()

    # ------------------------------------------------- called by the host
    def update(self, bin_name, percent):
        """Feed a reading straight to the alert engine (without storing a bin_levels row;
        echobin_core.services.record_level does both). Returns the kind of message queued
        ("FULL", "REMINDER", "EMPTIED") or None."""
        decision = self.engine.evaluate(bin_name, percent)
        if decision:
            self.wake()
        return decision[0] if decision else None

    # ------------------------------------------------------ message text
    def _where(self):
        return f"\nLocation: {self.location}" if self.location else ""

    def _stamp(self):
        return datetime.fromtimestamp(self.clock(), MYT).strftime("%d %b %Y, %H:%M:%S MYT")

    @staticmethod
    def _action(bin_name):
        if bin_name == "reject":
            return ("Arrange bin emptying and check the items by hand: the sorter was not "
                    "sure what they were.")
        return "Arrange bin emptying."

    def _full_text(self, bin_name, percent, severity="HIGH", alert_id=None):
        ref = f"\nAlert ID: #{alert_id}" if alert_id else ""
        return (f"🚨 3RHYTHM — BIN FULLNESS ALERT\n\n"
                f"Bin: {bin_name.title()}\n"
                f"Current Fullness: {percent}%\n"
                f"Status: {severity} PRIORITY{self._where()}{ref}\n\n"
                f"This bin has reached its fullness threshold ({self.settings.alert_percent}%) "
                f"and requires attention.\n\n"
                f"Recommended Action: {self._action(bin_name)}\n\n"
                f"Time: {self._stamp()}")

    def _reminder_text(self, bin_name, percent, minutes, severity="HIGH", alert_id=None):
        since = f" for {minutes} min" if minutes >= 1 else ""
        ref = f"\nAlert ID: #{alert_id}" if alert_id else ""
        return (f"⏰ 3RHYTHM — REMINDER: BIN STILL FULL\n\n"
                f"Bin: {bin_name.title()}\n"
                f"Current Fullness: {percent}%\n"
                f"Status: {severity} PRIORITY{self._where()}{ref}\n\n"
                f"This bin has been full{since} and still needs attention.\n\n"
                f"Recommended Action: {self._action(bin_name)}\n\n"
                f"Time: {self._stamp()}")

    def _text(self, n):
        kind, bin_name, percent, by = n["kind"], n["bin"], n["percent"], n["by_user"]
        if kind == "FULL":
            return self._full_text(bin_name, percent, n["severity"] or "HIGH", n["alert_id"])
        if kind == "REMINDER":
            alert = self.engine.get(n["alert_id"]) or {}
            minutes = int((n["epoch"] - alert.get("opened_epoch", n["epoch"])) // 60)
            return self._reminder_text(bin_name, percent, minutes, n["severity"] or "HIGH",
                                       n["alert_id"])
        if kind == "EMPTIED":
            who = f" by {by}" if by else ""
            return (f"✅ 3Rhythm: the {bin_name.upper()} bin was emptied{who} "
                    f"(now {percent}%). Thank you!")
        if kind == "RESOLVED":
            return (f"✅ 3Rhythm: alert #{n['alert_id']} for the {bin_name.upper()} bin was marked "
                    f"emptied by {by} in the dashboard.")
        if kind == "ACK":
            return f"👷 {by} is emptying the {bin_name.upper()} bin."
        return n["body"] or kind

    def status_text(self):
        now = self.clock()
        lines = ["3Rhythm bins right now:"]
        levels = self.engine.levels()
        for name in BIN_ORDER:
            reading = levels.get(name)
            if reading is None or now - reading[1] > STALE_SECONDS:
                lines.append(f"⚪ {name.title()}: no data")
                continue
            p = reading[0]
            mark = "🔴" if p >= self.settings.alert_percent else ("🟡" if p >= 60 else "🟢")
            lines.append(f"{mark} {name.title()}: {p}%")
        return "\n".join(lines)

    def report_text(self, kind="daily"):
        with self.store.tx() as conn:
            return reports.text(conn, kind)

    # ------------------------------------------------------------ sending
    def flush(self):
        """Send everything waiting, in this thread. Used by the tests."""
        self._deliver_pending()

    def _deliver_pending(self):
        if not self.enabled:
            return
        with self._send_lock:                      # one sender at a time, in order
            self.engine.expire_old()
            for n in self.engine.pending():
                try:
                    self._deliver(n)
                except Exception as exc:           # never let one bad message stop all alerts
                    self.engine.mark(n["id"], "failed", f"{type(exc).__name__}: {exc}")
                    print(f"[Telegram] Could not deliver a {n['kind']} message for the "
                          f"{n['bin']} bin ({type(exc).__name__}: {exc})")

    def _sender_loop(self):
        while True:
            self._wake.wait(2)                     # also picks up messages queued elsewhere
            self._wake.clear()
            try:
                self._deliver_pending()
                self._maybe_daily_report()
            except Exception as exc:
                print(f"[Telegram] sender problem ({type(exc).__name__}: {exc})")

    def _maybe_daily_report(self):
        hour = self.settings.daily_report_hour
        if hour < 0:
            return
        now = datetime.fromtimestamp(self.clock())
        if now.hour == hour and self._report_day != now.date():
            self._report_day = now.date()
            queue_report(self.store, self.report_text("daily"), True, self.clock)
            self.wake()

    def _last_button(self, alert_id):
        rows = self.store.read("SELECT message_id FROM notifications WHERE alert_id=? AND "
                               "kind IN ('FULL','REMINDER') AND message_id IS NOT NULL "
                               "ORDER BY id DESC LIMIT 1", (alert_id,))
        return rows[0][0] if rows else None

    def _deliver(self, n):
        kind = n["kind"]
        buttons = None
        old_button = self._last_button(n["alert_id"]) if n["alert_id"] else None
        if kind in BUTTON_KINDS:
            buttons = {"inline_keyboard": [[{"text": "✅ I'm on it",
                                             "callback_data": f"ack:{n['bin']}:{n['alert_id']}"}]]}
        if kind == "ACK" and n["body"] == "telegram":
            old_button = None                      # the button handler already removed it
        reply, attempts = self._send(self._text(n), buttons=buttons, count=True)
        ok = bool(reply and reply.get("ok"))
        message_id = (reply.get("result") or {}).get("message_id") if ok else None
        error = "" if ok else (self.last_error if reply is None else self._explain(reply))
        self.engine.mark(n["id"], "sent" if ok else "failed", error, message_id, attempts)
        self._beat("ok", f"Last message delivered: {kind} {n['bin']}".strip()) if ok else \
            self._beat("error", error=f"{kind} message not delivered: {error}")
        if ok and old_button and kind in ("REMINDER", "ACK", "EMPTIED", "RESOLVED"):
            self._remove_button(old_button)       # one live button per alert
        if kind != "REPORT":
            self._log(kind, n["bin"], n["percent"], ok, n["by_user"])

    def _log(self, kind, bin_name, percent, ok, by=""):
        """telegram_alerts.csv: the plain log older dashboards read (the database's
        notifications table is the full record)."""
        try:
            self._upgrade_log()
            new = not os.path.exists(self.log_file)
            with open(self.log_file, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(LOG_HEADER)
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.clock())),
                            kind, bin_name, "" if percent is None else percent, int(ok), by])
        except OSError as exc:
            print(f"[Telegram] could not write {self.log_file} ({exc})")

    def _upgrade_log(self):
        """The first version of the log had no "by" column. Add it so old files still load."""
        if not os.path.exists(self.log_file):
            return
        with open(self.log_file, newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        if rows and rows[0] == LOG_HEADER[:5]:
            rows = [LOG_HEADER] + [r + [""] for r in rows[1:]]
            with open(self.log_file, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows(rows)

    def _api(self, method, params, timeout=15):
        """Call the Telegram Bot API. Returns the decoded JSON, or None when Telegram could
        not be reached. A refusal from Telegram comes back as {"ok": false, ...} with its
        reason. The URL holds the token, so it is never printed."""
        url = f"{self.api_base}/bot{self.token}/{method}"
        data = urllib.parse.urlencode(params).encode("utf-8")
        try:
            with urllib.request.urlopen(url, data=data, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:          # Telegram answered with an error
            try:
                reply = json.loads(exc.read().decode("utf-8"))
            except (ValueError, OSError):
                reply = {}
            if not isinstance(reply, dict):
                reply = {}
            reply.setdefault("ok", False)
            reply.setdefault("error_code", exc.code)
            reply.setdefault("description", exc.reason or "")
            return reply
        except Exception as exc:                       # no internet, DNS, timeout...
            reason = getattr(exc, "reason", None) or exc
            self.last_error = f"{method}: could not reach Telegram ({type(exc).__name__}: {reason})"
            return None

    @staticmethod
    def _explain(reply):
        code = reply.get("error_code")
        why = reply.get("description") or "no reason given"
        hint = {401: " (the bot token is wrong or was revoked)",
                400: " (check ECHOBIN_TELEGRAM_CHAT_ID and that the bot is in the group)",
                403: " (the bot was removed from the group or blocked)",
                409: " (another program is already polling this bot; run only one)",
                429: " (too many messages; Telegram asked us to slow down)"}.get(code, "")
        return f"HTTP {code}: {why}{hint}"

    def _send(self, text, chat_id=None, buttons=None, count=False):
        params = {"chat_id": chat_id or self.chat_id, "text": text}
        if buttons:
            params["reply_markup"] = json.dumps(buttons)
        reply = None
        for attempt in range(1, SEND_ATTEMPTS + 1):
            reply = self._api("sendMessage", params)
            if reply and reply.get("ok"):
                return (reply, attempt) if count else reply
            if reply is None:
                problem, wait = self.last_error, 2 * attempt
            else:
                problem = "sendMessage refused: " + self._explain(reply)
                retry_after = (reply.get("parameters") or {}).get("retry_after")
                if reply.get("error_code") == 429 and retry_after:
                    wait = min(float(retry_after), 60)
                elif (reply.get("error_code") or 0) >= 500:
                    wait = 2 * attempt
                else:
                    wait = None                      # a wrong token or chat id will not fix itself
            print(f"[Telegram] {problem} (attempt {attempt}/{SEND_ATTEMPTS})")
            if wait is None or attempt == SEND_ATTEMPTS:
                break
            time.sleep(wait)
        print("[Telegram] Message NOT delivered. Check the internet, the bot token and that "
              "the bot is in the group.")
        return (reply, attempt) if count else reply

    def send_text(self, text, chat_id=None):
        reply = self._send(text, chat_id)
        return bool(reply and reply.get("ok"))

    def _remove_button(self, message_id, chat_id=None):
        self._api("editMessageReplyMarkup",
                  {"chat_id": chat_id or self.chat_id, "message_id": message_id,
                   "reply_markup": json.dumps({"inline_keyboard": []})})

    # ---------------------------------------------------------- listening
    def handle_callback(self, cb):
        """A worker pressed "I'm on it": the alert becomes "emptying in progress"."""
        msg = cb.get("message") or {}
        chat = (msg.get("chat") or {}).get("id")
        data = cb.get("data") or ""
        answer = lambda text: self._api("answerCallbackQuery", {
            "callback_query_id": cb.get("id"), "text": text})
        if str(chat) != self.chat_id or not data.startswith("ack:"):
            return
        bin_name, _, alert_id = data[4:].partition(":")    # "ack:<bin>" or "ack:<bin>:<id>"
        user = cb.get("from") or {}
        name = user.get("first_name") or user.get("username") or "A worker"
        with self.store.tx() as conn:
            alert = self.engine.open_alert(conn, bin_name)
        if alert is None or (alert_id.isdigit() and int(alert_id) != alert["id"]):
            answer("That bin is already emptied. Thank you!")
            return
        ok, reply = self.engine.start_emptying(alert["id"], name, source="telegram")
        answer(reply)
        if ok:
            if msg.get("message_id"):
                self._remove_button(msg["message_id"], chat)
            self.wake()                            # sends "<name> is emptying the bin"

    def handle_update(self, upd):
        if upd.get("callback_query"):
            self.handle_callback(upd["callback_query"])
            return
        msg = upd.get("message") or {}
        text = (msg.get("text") or "").strip()
        chat = (msg.get("chat") or {}).get("id")
        if not text.startswith("/") or chat is None:
            return
        command = text.split()[0].split("@")[0].lower()
        if command == "/id":                       # helps with setup, reveals nothing secret
            self.send_text(f"This chat's id is {chat}", chat_id=chat)
            return
        if str(chat) != self.chat_id:              # everything else: workers' group only
            return
        if command == "/status":
            self.send_text(self.status_text(), chat_id=chat)
        elif command == "/report":
            kind = "weekly" if "week" in text.lower() else "daily"
            self.send_text(self.report_text(kind), chat_id=chat)
        elif command in ("/start", "/help"):
            self.send_text("3Rhythm bot. I post here when a bin is full or emptied.\n"
                           "/status shows how full every bin is.\n"
                           "/report shows today's summary (/report week: last 7 days).",
                           chat_id=chat)

    def poll_once(self, wait=25):
        params = {"timeout": wait}
        if self._offset is not None:
            params["offset"] = self._offset
        reply = self._api("getUpdates", params, timeout=wait + 10)
        if not reply or not reply.get("ok"):
            problem = self.last_error if reply is None else "getUpdates refused: " + self._explain(reply)
            if problem != getattr(self, "_listen_problem", None):    # say it once, not every 5 s
                self._beat("error", error=problem)
                print(f"[Telegram] {problem}. /status and the 'I'm on it' button are paused "
                      "until this is fixed; alerts are still sent.")
                self._listen_problem = problem
            return False
        if getattr(self, "_listen_problem", 1) is not None or \
                self.clock() - getattr(self, "_last_ok_beat", 0) > 60:
            self._beat("ok", "Connected; listening for /status and button presses")
            self._last_ok_beat = self.clock()
        self._listen_problem = None
        for upd in reply.get("result", []):
            self._offset = upd["update_id"] + 1
            self.handle_update(upd)
        return True

    def _listen_loop(self):
        while True:
            try:
                ok = self.poll_once()
            except Exception as exc:               # a strange update must not stop /status
                print(f"[Telegram] Could not handle a Telegram update ({type(exc).__name__}: {exc})")
                ok = False
            if not ok:
                time.sleep(5)


# --------------------------------------------------------------- helper CLI
def _cli(argv):
    n = WorkerNotifier.from_env()
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "find-chat":
        if not n.token:
            print("Set ECHOBIN_TELEGRAM_BOT_TOKEN first.")
            return 1
        reply = n._api("getUpdates", {"timeout": 0})
        if not reply or not reply.get("ok"):
            print("Telegram refused or could not be reached. Most often the token is mistyped: "
                  "copy it again from BotFather and set it with no quotes or spaces.")
            return 1
        seen = {}
        for upd in reply.get("result", []):
            chat = (upd.get("message") or upd.get("my_chat_member") or {}).get("chat")
            if chat:
                seen[chat["id"]] = chat.get("title") or chat.get("first_name") or "private chat"
        if not seen:
            print("No chats yet. Add the bot to the group, send a message in the group "
                  "(for example /id), then run this again.")
            return 1
        for cid, name in seen.items():
            print(f"{cid}    {name}")
        print("Use the number of the workers' group as ECHOBIN_TELEGRAM_CHAT_ID.")
        return 0
    if cmd == "test":
        if not n.enabled:
            print("Set ECHOBIN_TELEGRAM_BOT_TOKEN and ECHOBIN_TELEGRAM_CHAT_ID first.")
            return 1
        ok = n.send_text("✅ 3Rhythm test message. Worker alerts are working.")
        print("Sent." if ok else "Failed.")
        return 0 if ok else 1
    if cmd == "report":
        from echobin_core.store import default_path
        db_path = argv[2] if len(argv) > 2 else default_path()
        if not os.path.exists(db_path):
            print(f"No database at {db_path}. Pass its path: report <path to echobin.db>")
            return 1
        n = WorkerNotifier.from_env(store=Store(db_path))
        text = n.report_text("daily")
        print(text)
        if not n.enabled:
            print("\n(Telegram not configured, so the report was only printed.)")
            return 0
        ok = n.send_text(text)
        print("Sent." if ok else "Failed.")
        return 0 if ok else 1
    print("Usage: python echobin_telegram.py find-chat | test | report [path to echobin.db]")
    return 1


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
