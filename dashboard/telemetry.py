"""
System status for the admin, worked out only from data that really arrived.

There is no separate "I am alive" message from the ESP32, so the dashboard never claims
more than the last bin reading or the last sound proves. In simulator mode no ESP32 exists
and the page says so.
"""
from datetime import datetime
from pathlib import Path

import echobin_db as db
import ui


def _file_age(paths):
    times = [p.stat().st_mtime for p in map(Path, paths) if p.exists()]
    return (datetime.now().timestamp() - max(times)) if times else None


def components(conn, source, files):
    """[(name, state, words, detail)]; state is 'ok', 'warn', 'bad' or '' (unknown)."""
    last = db.last_events(conn)
    levels = db.latest_levels(conn)
    fresh = [b for b in db.BIN_ORDER
             if b in levels and ui.seconds_ago(levels[b]["ts"]) <= ui.STALE_SECONDS]
    out = []

    simulated = bool(source) and source.get("kind") != "hardware"
    if source:
        link = "Simulator link" if simulated else "Hardware link"
        if source.get("ok"):
            out.append((link, "ok", "Connected",
                        f"Last answer {source['sim_time'][11:]} Malaysia time"))
        else:
            out.append((link, "warn", "Not reachable",
                        source.get("message") or "Trying again on every refresh"))
    if simulated:
        out.append(("ESP32 controller", "", "Simulated",
                    "No physical ESP32 is connected. All readings come from the simulator."))
    else:
        file_age = _file_age(files)
        if source:
            pass                          # the laptop's files are not on the website
        elif file_age is None:
            out.append(("Laptop recorder", "", "No files found",
                        "Start echobin_host.py live. It writes detections.csv and bin_levels.csv."))
        else:
            live = file_age <= ui.STALE_SECONDS
            out.append(("Laptop recorder", "ok" if live else "warn",
                        "Recording" if live else "Nothing new",
                        f"Data files last written {ui.human_age(file_age)}"))
        seen = max(filter(None, (last["level"], last["detection"])), default=None)
        if seen is None:
            out.append(("ESP32 controller", "", "Unknown", "Nothing has been received from it yet"))
        elif ui.seconds_ago(seen) <= ui.STALE_SECONDS:
            out.append(("ESP32 controller", "ok", "Reporting", f"Last heard {ui.age(seen)}"))
        else:
            out.append(("ESP32 controller", "warn", "Not heard from",
                        f"Last heard {ui.age(seen)}. It may be off or disconnected from Wi-Fi."))

    out.append(("Last sound" if simulated else "Microphone, last sound", "",
                ui.age(last["detection"]) if last["detection"] else "None yet",
                "Time of the last classified item. A quiet microphone and a broken one look the "
                "same until something is dropped."))
    n = len(fresh)
    out.append(("Bin level sensors", "ok" if n == len(db.BIN_ORDER) else "warn" if levels else "",
                f"{n} of {len(db.BIN_ORDER)} reporting",
                f"Last reading {ui.age(last['level'])}" if last["level"] else "No reading yet"))
    out.append(("Last successful sort", "", ui.age(last["sorted"]) if last["sorted"] else "None yet",
                last["sorted"] or "No item has been sent to a material bin yet"))
    return out


def issues(conn, source, alert_summary):
    """Things an administrator should look at now, as (state, text)."""
    out = []
    simulated = bool(source) and source.get("kind") != "hardware"
    if source and not source.get("ok"):
        out.append(("warn", source.get("message") or "The live data cannot be reached."))
    levels = db.latest_levels(conn)
    for name in db.BIN_ORDER:
        info = levels.get(name)
        state, words, percent = ui.bin_status(info)
        if info is None:
            out.append(("", f"{name.title()} bin: no reading yet."
                            + ("" if simulated else " The sensor may need calibration "
                               "(CAL EMPTY and CAL FULL).")))
        elif words == "Sensor silent":
            out.append(("warn", f"{name.title()} bin sensor is silent. Last reading "
                                f"{percent}%, {ui.age(info['ts'])}."))
        elif state == "bad":
            out.append(("bad", f"{name.title()} bin is {percent}% full."))
    if alert_summary["failed"]:
        out.append(("bad", f"Telegram messages that could not be sent: {alert_summary['failed']}. "
                           "See Alerts."))
    return out
