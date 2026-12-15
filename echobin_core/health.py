"""
System health from the `heartbeats` table, judged by age, never by "it worked once".

    online   news arrived within the component's timeout, and the last news was good
    stale    no news for longer than the timeout (Offline after 3x the timeout)
    offline  no news for a long time, or the program that reports it is offline
    error    the latest news was a failure
    unknown  nothing was ever reported (or the component cannot report in this setup)

Components report through services.heartbeat():

    host        echobin_host.py live, every 30 s
    simulator   sim_demo/sim_server.py, every 30 s
    esp32       any LEVEL/FULL/SORTED telemetry or audio packet from the ESP32
    audio       the UDP audio stream from the ESP32 (laptop host)
    classifier  model loaded, every inference, inference errors
    servo       SORT sent and SORTED confirmations (no periodic news: event-driven)
    telegram    configuration, every delivery and every poll of Telegram
    database    written by whoever fails to write; the dashboard also checks it live
"""
import time

from echobin_core.config import settings

COMPONENTS = {
    # name: (label, timeout seconds or None for event-driven, reporting process)
    "host": ("Laptop host service", "service", None),
    "simulator": ("3Rhythm Simulator", "service", None),
    "esp32": ("ESP32-S3 controller", "esp32", "host"),
    "audio": ("Audio receiver", "audio", "host"),
    "classifier": ("AI classifier", None, "*"),
    "servo": ("Servo controller", None, "host"),
    "telegram": ("Telegram bot", "telegram", "*"),
    "database": ("Database", None, "*"),
}
LABELS = {"online": "Online", "stale": "Stale", "offline": "Offline", "error": "Error",
          "unknown": "Unknown", "na": "Not available"}


def _timeout(kind):
    return {"service": settings.service_timeout_s, "esp32": settings.esp32_timeout_s,
            "audio": settings.audio_timeout_s, "telegram": settings.telegram_timeout_s}.get(kind)


def judge(row, timeout, now):
    """Status of one heartbeat row (dict) on its own."""
    if row is None:
        return "unknown"
    age = now - row["last_seen_epoch"]
    if row["state"] == "off":                      # e.g. Telegram without settings
        return "na"
    if row["state"] == "error":
        return "error"
    if timeout is None:
        return "online"
    if age <= timeout:
        return "online"
    return "stale" if age <= timeout * settings.offline_factor else "offline"


def overview(rows, now=None, mode="hardware"):
    """rows: heartbeat dicts. mode: 'hardware' (laptop host) or 'simulator'. Returns a list
    of {component, label, status, age, detail, error} in a fixed order."""
    now = now or time.time()
    by_name = {r["component"]: r for r in rows}
    service = "simulator" if mode == "simulator" else "host"
    service_status = judge(by_name.get(service), _timeout("service"), now)
    out = []
    for name, (label, kind, parent) in COMPONENTS.items():
        row = by_name.get(name)
        if mode == "simulator" and name in ("host", "esp32", "audio", "servo"):
            out.append({"component": name, "label": label, "status": "na", "age": None,
                        "detail": "Not part of the simulation: no physical ESP32, microphone "
                                  "or servos are connected.", "error": ""})
            continue
        if mode == "hardware" and name == "simulator":
            continue
        status = judge(row, _timeout(kind), now)
        detail = (row or {}).get("detail", "")
        # An event-driven component cannot be fresher than the program that reports it.
        if parent and status == "online" and service_status in ("stale", "offline", "unknown"):
            status = "stale" if service_status == "stale" else "offline"
            detail = (detail + "; " if detail else "") + "its reporting program is not running"
        out.append({"component": name, "label": label, "status": status,
                    "age": None if row is None else now - row["last_seen_epoch"],
                    "detail": detail or ("Nothing reported yet" if row is None else ""),
                    "error": (row or {}).get("error", "") if status == "error" else ""})
    return out
