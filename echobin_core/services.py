"""
The application services that the laptop host (real ESP32) and the simulator both call.

    record_detection   an item was classified: one detections row + audit events
    sort_sent          the SORT command left the laptop (or could not)
    confirm_sort       the ESP32 reported "SORTED <bin>": its servo sequence finished
    record_level       a bin reading: bin_levels row + alert evaluation (Telegram outbox)
    record_event       one audit-trail line, for a detection or a service
    report_error       a service error: an "error" event + the component's heartbeat
    heartbeat          "this component is alive" (or failing), for the System page
    review             an administrator's answer for a detection (original guess kept)

Hardware communication stays in echobin_host.py and the simulator; presentation stays in
the dashboard. This module only decides what is stored and what it means.
"""
import json
import time
import uuid

from echobin_core import store as store_mod
from echobin_core.alerts import AlertEngine
from echobin_core.config import MATERIALS, settings

# What each detection goes through (the audit trail on the History page).
EVENT_KINDS = {
    "audio_captured": "Audio captured",
    "audio_received": "Audio received",
    "classified": "AI classification completed",
    "reviewed": "Classification reviewed",
    "sort_command": "Sorting command generated",
    "sort_sent": "Sorting command transmitted",
    "sort_not_sent": "Sorting command not transmitted",
    "sort_confirmed": "Servo sequence confirmed by the ESP32",
    "sort_unconfirmed": "No confirmation from the ESP32",
    "stored": "Database record completed",
    "error": "Error",
}

# detections.sort_status. Only "confirmed" means the ESP32 reported back, and even then it
# confirms the servo sequence ran, not that the item physically fell into the bin.
SORT_STATUSES = {
    "pending": "Command generated",
    "sent": "Command sent, no confirmation yet",
    "confirmed": "Servo sequence confirmed by the ESP32",
    "unconfirmed": "Sent, the ESP32 never confirmed",
    "failed": "Command could not be sent",
    "dry_run": "Not sent (dry run)",
    "simulated": "Simulated, no hardware",
}

REVIEW_STATUSES = ("confirmed", "corrected", "ambiguous")


def new_uid(prefix="D"):
    """Short, unique, readable id: D-20261215-1a2b3c4d."""
    return f"{prefix}-{time.strftime('%Y%m%d')}-{uuid.uuid4().hex[:8]}"


def _ts(store):
    return store_mod.now_ts(store.clock)


# ------------------------------------------------------------------ events
def record_event(store, kind, detail="", detection_uid=None, source="", conn=None, ts=None):
    def write(c):
        c.execute("INSERT INTO events(ts, detection_uid, kind, detail, source) VALUES(?,?,?,?,?)",
                  (ts or _ts(store), detection_uid, kind, str(detail)[:500], source))
    if conn is not None:
        write(conn)
    else:
        with store.tx() as c:
            write(c)


def heartbeat(store, component, state="ok", detail="", error="", conn=None):
    """state: 'ok' (working), 'error' (failing now) or 'off' (switched off / not configured)."""
    now = store.clock()

    def write(c):
        c.execute(
            "INSERT INTO heartbeats(component, state, detail, error, last_seen_epoch, "
            "last_ok_epoch, last_error_epoch, updated_ts) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(component) DO UPDATE SET state=excluded.state, "
            "detail=CASE WHEN excluded.detail != '' THEN excluded.detail ELSE heartbeats.detail END, "
            "error=CASE WHEN excluded.state='error' THEN excluded.error ELSE heartbeats.error END, "
            "last_seen_epoch=excluded.last_seen_epoch, "
            "last_ok_epoch=COALESCE(excluded.last_ok_epoch, heartbeats.last_ok_epoch), "
            "last_error_epoch=COALESCE(excluded.last_error_epoch, heartbeats.last_error_epoch), "
            "updated_ts=excluded.updated_ts",
            (component, state, detail[:300], error[:300], now,
             now if state != "error" else None, now if state == "error" else None, _ts(store)))
    if conn is not None:
        write(conn)
    else:
        with store.tx() as c:
            write(c)


def report_error(store, component, message, detection_uid=None):
    """Log a service error where the administrator can see it (never swallowed)."""
    print(f"[{component}] ERROR: {message}")
    try:
        with store.tx() as c:
            record_event(store, "error", message, detection_uid, component, conn=c)
            heartbeat(store, component, "error", error=message, conn=c)
    except Exception as exc:                         # the database itself is failing
        print(f"[{component}] could not store the error ({type(exc).__name__}: {exc})")


# -------------------------------------------------------------- detections
def record_detection(store, predicted, confidence, sent_to_bin, *, source, probs=None,
                     audio_ref=None, uid=None, captured_detail="", sort_status="pending",
                     ts=None):
    """Store one classified item and its first audit events. Returns its uid.
    confidence must be the model's real score; there is no default on purpose."""
    if predicted is None or confidence is None:
        raise ValueError("a detection needs the model's prediction and its confidence")
    confidence = float(confidence)
    if not 0.0 <= confidence <= 1.0:
        raise ValueError(f"confidence must be between 0 and 1, got {confidence}")
    uid = uid or new_uid()
    ts = ts or _ts(store)
    needs_review = int(confidence < settings.review_confidence)
    with store.tx() as conn:
        conn.execute(
            "INSERT INTO detections(ts, predicted, confidence, sent_to_bin, uid, source, probs, "
            "audio_ref, needs_review, sort_status) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (ts, predicted.lower(), confidence, sent_to_bin.lower(), uid, source,
             json.dumps({k: round(float(v), 4) for k, v in probs.items()}) if probs else None,
             audio_ref, needs_review, sort_status))
        record_event(store, "audio_captured", captured_detail, uid, source, conn, ts)
        detail = f"{predicted} at {confidence:.0%}"
        if sent_to_bin == "reject" and predicted != "reject":
            detail += f", below the {settings.conf_min:.0%} threshold, so the reject bin"
        if needs_review:
            detail += f"; flagged for review (below {settings.review_confidence:.0%})"
        record_event(store, "classified", detail, uid, "classifier", conn, ts)
        record_event(store, "sort_command", f"SORT {sent_to_bin}", uid, source, conn, ts)
        record_event(store, "stored", "detections row written", uid, "database", conn, ts)
    return uid


def sort_sent(store, uid, ok, detail="", status=None):
    """The SORT command was transmitted (ok) or not. status overrides the stored status
    (dry_run, simulated)."""
    status = status or ("sent" if ok else "failed")
    with store.tx() as conn:
        conn.execute("UPDATE detections SET sort_status=? WHERE uid=?", (status, uid))
        record_event(store, "sort_sent" if ok else "sort_not_sent", detail, uid, "servo", conn)


def confirm_sort(store, bin_name, within_s=None):
    """The ESP32 sent "SORTED <bin>". Matches it to the newest sent command for that bin
    within the confirmation window. Returns the uid it confirmed, or None (and logs it)."""
    within_s = within_s or settings.sort_confirm_s
    since = store_mod.now_ts(lambda: store.clock() - within_s)
    with store.tx() as conn:
        row = conn.execute(
            "SELECT uid FROM detections WHERE sort_status='sent' AND sent_to_bin=? AND ts >= ? "
            "ORDER BY id DESC LIMIT 1", (bin_name, since)).fetchone()
        heartbeat(store, "servo", "ok", f"Last servo sequence finished: {bin_name}", conn=conn)
        if row is None:
            record_event(store, "sort_confirmed", f"SORTED {bin_name} with no matching command "
                         "(manual test or a late reply)", None, "servo", conn)
            return None
        conn.execute("UPDATE detections SET sort_status='confirmed' WHERE uid=?", (row[0],))
        record_event(store, "sort_confirmed", f"ESP32 reported SORTED {bin_name}. This confirms "
                     "the servo sequence ran, not that the item fell in.", row[0], "servo", conn)
        return row[0]


def expire_unconfirmed(store, within_s=None):
    """Sent commands without a confirmation after the window become 'unconfirmed'."""
    within_s = within_s or settings.sort_confirm_s
    before = store_mod.now_ts(lambda: store.clock() - within_s)
    with store.tx() as conn:
        uids = [r[0] for r in conn.execute(
            "SELECT uid FROM detections WHERE sort_status='sent' AND ts < ?", (before,))]
        for uid in uids:
            conn.execute("UPDATE detections SET sort_status='unconfirmed' WHERE uid=?", (uid,))
            record_event(store, "sort_unconfirmed", f"No SORTED reply within {within_s:.0f} s",
                         uid, "servo", conn)
        if uids:
            heartbeat(store, "servo", "error", error=f"{len(uids)} sort command(s) were not "
                      "confirmed by the ESP32", conn=conn)
    return uids


# ------------------------------------------------------------------- levels
def record_level(store, bin_name, percent, distance_mm, *, engine=None, kind="LEVEL",
                 source="hardware", uid=None, write_row=True):
    """Store a bin reading and evaluate its alert in the same transaction. Returns the
    alert decision (kind, alert_id) or None. write_row=False evaluates without storing a
    row (the simulator's once-a-minute repeat of an unchanged level)."""
    percent = max(0, min(100, int(percent)))
    engine = engine or AlertEngine(store)
    with store.tx() as conn:
        if write_row:
            conn.execute("INSERT OR IGNORE INTO bin_levels(ts, kind, bin, percent, distance_mm, "
                         "uid, source) VALUES(?,?,?,?,?,?,?)",
                         (_ts(store), kind, bin_name.lower(), percent, int(distance_mm), uid, source))
        if kind != "LEVEL":                          # FULL sensor records repeat the reading
            return None
        return engine.evaluate(bin_name.lower(), percent, conn)


# ------------------------------------------------------------------- review
def review(store, detection_id, status, label=None, note="", by=""):
    """An administrator's answer. status: confirmed (the guess was right), corrected (label
    is the real material), ambiguous (could not tell; excluded from accuracy) or None
    (clear the review). The model's original guess is never overwritten."""
    if status not in (*REVIEW_STATUSES, None):
        raise ValueError(f"unknown review status: {status!r}")
    with store.tx() as conn:
        row = conn.execute("SELECT predicted, true_label, uid FROM detections WHERE id=?",
                           (int(detection_id),)).fetchone()
        if row is None:
            raise ValueError(f"no detection {detection_id}")
        predicted, old, uid = row
        if status == "confirmed":
            label = predicted
        if status in ("confirmed", "corrected"):
            if label not in MATERIALS:
                raise ValueError(f"unknown material: {label!r}")
            if label == predicted:
                status = "confirmed"
        else:
            label = None
        conn.execute("UPDATE detections SET true_label=?, review_status=?, review_note=?, "
                     "reviewed_at=? WHERE id=?",
                     (label, status, note[:300] or None, _ts(store) if status else None,
                      int(detection_id)))
        conn.execute("INSERT INTO review_log(ts, detection_id, old_label, new_label, status, "
                     "note, by_user) VALUES(?,?,?,?,?,?,?)",
                     (_ts(store), int(detection_id), old, label, status or "cleared",
                      note[:300], by[:60]))
        if uid:
            what = {"confirmed": f"confirmed as {label}", "corrected": f"corrected to {label}",
                    "ambiguous": "flagged as ambiguous", None: "review cleared"}[status]
            record_event(store, "reviewed", what + (f" ({note})" if note else ""), uid,
                         "admin", conn)
    return status
