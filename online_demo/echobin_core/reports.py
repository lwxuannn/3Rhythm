"""
Daily and weekly summaries, built only from stored records.

Nothing here estimates weight, CO2 or money saved: the system does not measure them.
"""
from datetime import datetime, timedelta

from echobin_core.config import BIN_ORDER, TS_FORMAT


def period_bounds(kind="daily", now=None):
    """(start, end, label) as timestamp strings. daily = today so far, weekly = last 7 days."""
    now = now or datetime.now()
    if kind == "weekly":
        start = (now - timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)
        label = f"{start:%d %b} to {now:%d %b %Y}"
    else:
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        label = f"{now:%d %b %Y}"
    return start.strftime(TS_FORMAT), now.strftime(TS_FORMAT), label


def summary(conn, start, end):
    counts = dict(conn.execute(
        "SELECT sent_to_bin, COUNT(*) FROM detections WHERE ts >= ? AND ts < ? "
        "GROUP BY sent_to_bin", (start, end)).fetchall())
    reviewed, wrong = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(true_label != predicted), 0) FROM detections "
        "WHERE ts >= ? AND ts < ? AND true_label IS NOT NULL", (start, end)).fetchone()
    alerts = conn.execute("SELECT COUNT(*) FROM alerts WHERE opened_ts >= ? AND opened_ts < ?",
                          (start, end)).fetchone()[0]
    open_now = [r[0] for r in conn.execute(
        "SELECT bin FROM alerts WHERE status != 'resolved' ORDER BY id")]
    emptied = conn.execute("SELECT COUNT(*) FROM collections WHERE completed_ts >= ? AND "
                           "completed_ts < ?", (start, end)).fetchone()[0]
    failed = conn.execute("SELECT COUNT(*) FROM notifications WHERE status = 'failed' AND "
                          "ts >= ? AND ts < ?", (start, end)).fetchone()[0]
    return {"total": sum(counts.values()),
            "by_bin": {b: counts.get(b, 0) for b in BIN_ORDER},
            "reviewed": reviewed, "corrected": wrong, "alerts": alerts,
            "attention": open_now, "emptied": emptied, "failed_messages": failed}


def text(conn, kind="daily", now=None):
    start, end, label = period_bounds(kind, now)
    s = summary(conn, start, end)
    title = "3RHYTHM DAILY REPORT" if kind == "daily" else "3RHYTHM WEEKLY REPORT"
    lines = [title, label, "", f"Total detections: {s['total']}"]
    for b in ["plastic", "metal", "glass", "paper"]:
        lines.append(f"{b.title()}: {s['by_bin'][b]}")
    lines.append(f"Rejected: {s['by_bin']['reject']}")
    lines += ["", f"Bins requiring attention: {len(s['attention'])}"
              + (f" ({', '.join(b.title() for b in s['attention'])})" if s["attention"] else ""),
              f"Full-bin alerts: {s['alerts']}",
              f"Completed emptying operations: {s['emptied']}",
              f"Items reviewed by an admin: {s['reviewed']} ({s['corrected']} corrected)"]
    if s["failed_messages"]:
        lines.append(f"Telegram messages that failed: {s['failed_messages']}")
    lines += ["", "Counts come from stored records only."]
    return "\n".join(lines)
