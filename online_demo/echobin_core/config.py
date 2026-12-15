"""
Every 3Rhythm threshold and timeout, in one place.

Before this module the same numbers lived in the firmware, echobin_telegram.py, the simulator
and the dashboard, and two of them disagreed (the dashboard re-armed alerts at 75%, the bot at
30%). Now the Python side reads them all from here. Each value can be changed with the
environment variable named next to it; a bad value is ignored with a warning, never a crash.

The firmware keeps its own copy of FULL_ALERT_PERCENT (80) because it runs on the ESP32. Its
75% re-arm only decides when the ESP32 sends another "FULL" sensor record; the alert lifecycle
(and Telegram) uses EMPTIED_PERCENT below.
"""
import os
import sys

BIN_ORDER = ["glass", "metal", "plastic", "paper", "reject"]   # left to right, as built
MATERIALS = ["glass", "metal", "paper", "plastic"]              # what the model can predict
TS_FORMAT = "%Y-%m-%d %H:%M:%S"                                  # local time, as stored


def _number(name, default, low, high, cast=float):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = cast(float(raw))
    except ValueError:
        print(f"[config] {name}={raw!r} is not a number; using {default}", file=sys.stderr)
        return default
    if not low <= value <= high:
        print(f"[config] {name}={raw} is outside {low}..{high}; using {default}", file=sys.stderr)
        return default
    return value


class Settings:
    """Read once per process. Call Settings() again to pick up changed variables (tests)."""

    def __init__(self):
        # --- bin fullness alerts
        self.alert_percent = _number("ECHOBIN_ALERT_PERCENT", 80, 1, 100, int)
        self.critical_percent = _number("ECHOBIN_CRITICAL_PERCENT", 95, 1, 100, int)
        self.emptied_percent = _number("ECHOBIN_EMPTIED_PERCENT", 30, 0, 99, int)
        if self.emptied_percent >= self.alert_percent:
            print("[config] ECHOBIN_EMPTIED_PERCENT must be below the alert level; using 30",
                  file=sys.stderr)
            self.emptied_percent = min(30, self.alert_percent - 1)
        self.critical_percent = max(self.critical_percent, self.alert_percent)
        self.remind_minutes = _number("ECHOBIN_REMIND_MINUTES", 30, 1, 24 * 60)
        self.ack_minutes = _number("ECHOBIN_ACK_MINUTES", 60, 0, 24 * 60)
        # an un-alerted bin that drops by this many points still counts as emptied
        self.emptying_drop_points = _number("ECHOBIN_EMPTYING_DROP", 40, 5, 100, int)
        # a queued message older than this is not sent any more (it would be misleading)
        self.notify_max_age_s = _number("ECHOBIN_NOTIFY_MAX_AGE_MINUTES", 60, 1, 24 * 60) * 60

        # --- classification
        self.conf_min = _number("ECHOBIN_CONF_MIN", 0.40, 0, 1)          # below: reject bin
        self.review_confidence = _number("ECHOBIN_REVIEW_CONFIDENCE", 0.60, 0, 1)
        self.min_verified = _number("ECHOBIN_MIN_VERIFIED", 10, 1, 10_000, int)

        # --- health: seconds without news before a component is Stale, then Offline
        self.esp32_timeout_s = _number("ECHOBIN_ESP32_TIMEOUT", 30, 5, 3600)     # LEVEL every 5 s
        self.audio_timeout_s = _number("ECHOBIN_AUDIO_TIMEOUT", 10, 2, 3600)     # stream ~31 packets/s
        self.service_timeout_s = _number("ECHOBIN_SERVICE_TIMEOUT", 90, 10, 3600)  # host/simulator beat
        self.telegram_timeout_s = _number("ECHOBIN_TELEGRAM_TIMEOUT", 120, 30, 3600)
        self.sort_confirm_s = _number("ECHOBIN_SORT_CONFIRM_SECONDS", 15, 3, 120)
        self.offline_factor = 3            # Stale after 1x the timeout, Offline after 3x

        # --- reports
        hour = os.environ.get("ECHOBIN_DAILY_REPORT_HOUR", "").strip()
        self.daily_report_hour = _number("ECHOBIN_DAILY_REPORT_HOUR", -1, 0, 23, int) if hour else -1

    def severity(self, percent):
        return "CRITICAL" if percent >= self.critical_percent else "HIGH"


settings = Settings()


def data_dir(default="."):
    """Where echobin.db and the CSV logs live (ECHOBIN_DATA_DIR, else the current folder)."""
    return os.environ.get("ECHOBIN_DATA_DIR", "").strip() or default
