"""
3Rhythm admin database (SQLite).

The laptop script (echobin_host.py) writes two CSV files while it runs:
    detections.csv   time, predicted, confidence, sent_to_bin
    bin_levels.csv   time, type (LEVEL or FULL), bin, percent, distance_mm

This module copies new rows from those CSVs into one SQLite file (echobin.db).
The import is incremental and safe to repeat: calling sync() twice never
creates duplicates. The database is the long-term store; the CSVs can be
deleted or rotated without losing history.

Since the shared services (echobin_core) the laptop host and the simulator also write
straight into echobin.db; rows that carry a detection id (uid) are then imported only once.
The schema, its migrations and the backup before an upgrade live in echobin_core/store.py;
this module holds the dashboard's read queries (pandas) and the CSV import.
"""
import csv
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # echobin_core
from echobin_core import metrics, reports, services, store as core_store  # noqa: E402
from echobin_core.config import BIN_ORDER, MATERIALS, TS_FORMAT  # noqa: E402,F401

SCHEMA = """  -- version 1, kept for reference; echobin_core.store creates and upgrades it
CREATE TABLE IF NOT EXISTS detections(
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    predicted   TEXT NOT NULL,      -- the model's top guess
    confidence  REAL NOT NULL,      -- 0..1
    sent_to_bin TEXT NOT NULL,      -- bin the item was sent to (reject if unsure)
    true_label  TEXT,               -- filled in by the admin review (NULL = not reviewed)
    reviewed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_detections_ts ON detections(ts);

CREATE TABLE IF NOT EXISTS bin_levels(
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    kind        TEXT NOT NULL,      -- LEVEL or FULL
    bin         TEXT NOT NULL,
    percent     INTEGER NOT NULL,
    distance_mm INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_levels_bin_ts ON bin_levels(bin, ts);

CREATE TABLE IF NOT EXISTS import_state(
    source        TEXT PRIMARY KEY,
    rows_imported INTEGER NOT NULL,
    fingerprint   TEXT NOT NULL
);
"""


def connect(path):
    """Open echobin.db, creating or upgrading it (see echobin_core/store.py)."""
    return core_store.connect(path)


# ------------------------------------------------------------------- import
def _valid_detection(row):
    """time, predicted, confidence, sent_to_bin[, uid]"""
    if len(row) not in (4, 5):
        return None
    ts, predicted, conf, sent = (c.strip() for c in row[:4])
    uid = row[4].strip() or None if len(row) == 5 else None
    try:
        datetime.strptime(ts, TS_FORMAT)
        conf = float(conf)
    except ValueError:
        return None
    if not predicted or not sent or not 0 <= conf <= 1:
        return None
    return (ts, predicted.lower(), conf, sent.lower(), uid,
            int(conf < services.settings.review_confidence))


def _valid_level(row):
    """time, type, bin, percent, distance_mm[, uid]"""
    if len(row) not in (5, 6):
        return None
    ts, kind, bin_name, percent, mm = (c.strip() for c in row[:5])
    uid = row[5].strip() or None if len(row) == 6 else None
    try:
        datetime.strptime(ts, TS_FORMAT)
        percent, mm = int(percent), int(mm)
    except ValueError:
        return None
    if kind not in ("LEVEL", "FULL") or not bin_name or not 0 <= percent <= 100:
        return None
    return (ts, kind, bin_name.lower(), percent, mm, uid)


def _import(conn, source, csv_path, validate, insert_sql, keep=None):
    """Copy rows that were not imported yet. Returns how many rows were added."""
    csv_path = Path(csv_path)
    if not csv_path.exists():
        return 0
    with open(csv_path, newline="", encoding="utf-8", errors="replace") as f:
        data = list(csv.reader(f))[1:]            # first line is the header
    if not data:
        return 0

    # If the file was replaced or truncated, its first row changes: start over.
    fingerprint = ",".join(data[0])
    state = conn.execute(
        "SELECT rows_imported, fingerprint FROM import_state WHERE source = ?", (source,)
    ).fetchone()
    start = 0
    if state and state[1] == fingerprint and state[0] <= len(data):
        start = state[0]

    batch, done = [], start
    for i in range(start, len(data)):
        record = validate(data[i])
        if record is None:
            if i == len(data) - 1:
                break                              # last line may still be mid-write
            done = i + 1                           # bad line in the middle: skip it
            continue
        batch.append(record)
        done = i + 1

    if state and state[1] == fingerprint and done == state[0]:
        return 0                                    # nothing new: leave the file untouched
    if keep is not None:
        batch = [r for r in batch if keep(r)]
    before = conn.total_changes
    with conn:                                      # one transaction
        conn.executemany(insert_sql, batch)
        added = conn.total_changes - before         # rows already in the database are skipped
        conn.execute(
            "INSERT INTO import_state(source, rows_imported, fingerprint) VALUES(?,?,?) "
            "ON CONFLICT(source) DO UPDATE SET rows_imported = excluded.rows_imported, "
            "fingerprint = excluded.fingerprint",
            (source, done, fingerprint),
        )
    return added


def sync(conn, detections_csv, levels_csv):
    """Import new rows from both CSV files. Returns (new_detections, new_levels)."""
    new_det = _import(
        conn, "detections", detections_csv, _valid_detection,
        "INSERT OR IGNORE INTO detections(ts, predicted, confidence, sent_to_bin, uid, "
        "needs_review, source) VALUES(?,?,?,?,?,?,'import')",
    )

    # The firmware reports every bin every 5 s. Keep one LEVEL reading per bin per
    # minute (and every FULL alert) so the database stays small.
    last_minute = dict(conn.execute(
        "SELECT bin, MAX(substr(ts, 1, 16)) FROM bin_levels WHERE kind = 'LEVEL' GROUP BY bin"
    ).fetchall())

    def keep_level(record):
        ts, kind, bin_name = record[0], record[1], record[2]
        if kind == "FULL":
            return True
        minute = ts[:16]
        if last_minute.get(bin_name) == minute:
            return False
        last_minute[bin_name] = minute
        return True

    new_lvl = _import(
        conn, "bin_levels", levels_csv, _valid_level,
        "INSERT OR IGNORE INTO bin_levels(ts, kind, bin, percent, distance_mm, uid, source) "
        "VALUES(?,?,?,?,?,?,'import')",
        keep=keep_level,
    )
    return new_det, new_lvl


# ------------------------------------------------------------------ queries
def since(hours):
    """Start timestamp for 'the last N hours' (None = all time)."""
    if hours is None:
        return None
    return (datetime.now() - timedelta(hours=hours)).strftime(TS_FORMAT)


def _where(start, end=None):
    """Rows from start (inclusive) up to end (exclusive); None means no limit."""
    parts = [(sql, value) for sql, value in (("ts >= ?", start), ("ts < ?", end)) if value]
    if not parts:
        return "", ()
    return "WHERE " + " AND ".join(p[0] for p in parts), tuple(p[1] for p in parts)


def detections(conn, start=None):
    where, params = _where(start)
    df = pd.read_sql_query(
        "SELECT id, ts, predicted, confidence, sent_to_bin, true_label "
        f"FROM detections {where} ORDER BY ts, id", conn, params=params)
    df["ts"] = pd.to_datetime(df["ts"], format=TS_FORMAT)
    return df


def levels(conn, start=None):
    where, params = _where(start)
    df = pd.read_sql_query(
        f"SELECT id, ts, kind, bin, percent, distance_mm FROM bin_levels {where} ORDER BY ts, id",
        conn, params=params)
    df["ts"] = pd.to_datetime(df["ts"], format=TS_FORMAT)
    return df


def summary(conn, start=None, end=None):
    """Headline numbers. Rates are None when there is nothing to divide by."""
    where, params = _where(start, end)
    total, sorted_n, rejected, avg_conf = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(sent_to_bin != 'reject'), 0), "
        f"COALESCE(SUM(sent_to_bin = 'reject'), 0), AVG(confidence) FROM detections {where}",
        params).fetchone()
    reviewed, bin_correct, guess_correct, reviewed_sorted = conn.execute(
        "SELECT COUNT(true_label), COALESCE(SUM(true_label = sent_to_bin), 0), "
        "COALESCE(SUM(true_label = predicted), 0), "
        "COALESCE(SUM(true_label IS NOT NULL AND sent_to_bin != 'reject'), 0) "
        f"FROM detections {where}", params).fetchone()

    def rate(n, d):
        return n / d if d else None

    return {
        "total": total, "sorted": sorted_n, "rejected": rejected, "avg_confidence": avg_conf,
        "success_rate": rate(sorted_n, total),
        "reject_rate": rate(rejected, total),
        "reviewed": reviewed,
        "verified_rate": rate(bin_correct, reviewed),     # item went to the right bin
        "guess_rate": rate(guess_correct, reviewed),      # model's top guess was right
        "reviewed_sorted": reviewed_sorted,
        # of the checked items in a material bin, the share that belonged there
        "sorted_correct_rate": rate(bin_correct, reviewed_sorted),
    }


def timeline(conn, start=None, bucket="60min"):
    """Sorted vs rejected drops per time bucket (index = bucket start)."""
    wide = material_timeline(conn, start, bucket)
    if wide.empty:
        return pd.DataFrame(columns=["Sorted", "Rejected"])
    return pd.DataFrame({"Sorted": wide.drop(columns="reject").sum(axis=1),
                         "Rejected": wide["reject"]})


def material_timeline(conn, start=None, bucket="60min"):
    """Drops per time bucket, one column per bin the item was sent to. Quiet buckets in
    between are zero, so they do not disappear from the time axis."""
    df = detections(conn, start)
    if df.empty:
        return pd.DataFrame(columns=BIN_ORDER)
    wide = pd.crosstab(df["ts"].dt.floor(bucket), df["sent_to_bin"])
    cols = BIN_ORDER + [b for b in wide.columns if b not in BIN_ORDER]
    wide = wide.reindex(columns=cols, fill_value=0)
    wide.index.name, wide.columns.name = "bucket", None
    return wide.asfreq(bucket, fill_value=0)


def verified_timeline(conn, start=None, bucket="60min"):
    """Share of reviewed drops that went to the right bin, per time bucket (0..1).
    Only buckets with at least one reviewed drop are included."""
    df = detections(conn, start).dropna(subset=["true_label"])
    if df.empty:
        return pd.Series(dtype="float64")
    return (df["true_label"] == df["sent_to_bin"]).groupby(df["ts"].dt.floor(bucket)).mean()


def counts_by_bin(conn, start=None):
    where, params = _where(start)
    rows = conn.execute(
        f"SELECT sent_to_bin, COUNT(*) FROM detections {where} GROUP BY sent_to_bin", params
    ).fetchall()
    counts = pd.Series(dict(rows), dtype="int64")
    order = BIN_ORDER + [b for b in counts.index if b not in BIN_ORDER]
    return counts.reindex(order, fill_value=0)


def confidence_histogram(conn, start=None):
    df = detections(conn, start)
    labels = [f"{i * 10:02d}-{i * 10 + 10}%" for i in range(10)]   # zero-padded so they sort
    if df.empty:
        return pd.Series(0, index=labels)
    cut = pd.cut(df["confidence"].clip(0, 1), bins=[i / 10 for i in range(11)],
                 include_lowest=True, labels=labels)
    return cut.value_counts(sort=False).reindex(labels, fill_value=0)


def latest_levels(conn):
    """Most recent reading per bin: {bin: {"percent", "distance_mm", "ts"}}."""
    rows = conn.execute(
        "SELECT l.bin, l.percent, l.distance_mm, l.ts FROM bin_levels l "
        "JOIN (SELECT bin, MAX(id) AS mid FROM bin_levels GROUP BY bin) m ON l.id = m.mid"
    ).fetchall()
    return {b: {"percent": p, "distance_mm": mm, "ts": ts} for b, p, mm, ts in rows}


def level_history(conn, start=None, bucket="60min"):
    """Average fullness per bin per time bucket (columns = bins)."""
    df = levels(conn, start)
    if df.empty:
        return pd.DataFrame()
    df["bucket"] = df["ts"].dt.floor(bucket)
    wide = df.pivot_table(index="bucket", columns="bin", values="percent", aggfunc="mean")
    cols = [b for b in BIN_ORDER if b in wide.columns] + \
           [b for b in wide.columns if b not in BIN_ORDER]
    return wide[cols]


def full_alerts(conn, limit=20):
    return pd.read_sql_query(
        "SELECT ts, bin, percent FROM bin_levels WHERE kind = 'FULL' ORDER BY id DESC LIMIT ?",
        conn, params=(limit,))


def last_events(conn):
    """Times of the newest drop, the newest drop sorted into a material bin and the newest
    bin reading (None when there is none)."""
    det, ok = conn.execute(
        "SELECT MAX(ts), MAX(CASE WHEN sent_to_bin != 'reject' THEN ts END) FROM detections"
    ).fetchone()
    level = conn.execute("SELECT MAX(ts) FROM bin_levels").fetchone()[0]
    return {"detection": det, "sorted": ok, "level": level}


# ------------------------------------------------------------------- review
REVIEW_FILTERS = {                     # the review table's "Show" menu
    "All items": "1 = 1",
    "Not reviewed yet": "review_status IS NULL AND true_label IS NULL",
    "Low confidence, not reviewed": "needs_review = 1 AND review_status IS NULL "
                                    "AND true_label IS NULL",
    "Rejected items": "sent_to_bin = 'reject'",
    "Corrected items": "true_label IS NOT NULL AND true_label != predicted",
    "Ambiguous items": "review_status = 'ambiguous'",
}


def recent_ids(conn, limit=50, show="All items", guess=None):
    """Newest item ids for one REVIEW_FILTERS entry, optionally for one model guess only."""
    return [r[0] for r in conn.execute(
        f"SELECT id FROM detections WHERE {REVIEW_FILTERS[show]} "
        "AND (? IS NULL OR predicted = ?) ORDER BY id DESC LIMIT ?", (guess, guess, limit))]


def next_to_review(conn, skip=()):
    """Newest drop without a true label, as a dict, or None."""
    marks = ",".join("?" * len(skip))
    row = conn.execute(
        "SELECT id, ts, predicted, confidence, sent_to_bin, needs_review, uid, probs "
        "FROM detections WHERE true_label IS NULL AND review_status IS NULL "
        f"AND id NOT IN ({marks}) ORDER BY id DESC LIMIT 1",
        tuple(skip)).fetchone()
    if not row:
        return None
    item = dict(zip(("id", "ts", "predicted", "confidence", "sent_to_bin", "needs_review",
                     "uid", "probs"), row))
    item["probs"] = json.loads(item["probs"]) if item["probs"] else None
    return item


def detections_by_ids(conn, ids):
    """Rows for the given ids, in the order given. Ids that no longer exist are left out
    (the website's database starts over when the simulator restarts)."""
    cols = ["id", "ts", "predicted", "confidence", "sent_to_bin", "true_label",
            "review_status", "needs_review", "uid", "sort_status"]
    if not ids:
        return pd.DataFrame(columns=cols)
    marks = ",".join("?" * len(ids))
    df = pd.read_sql_query(
        f"SELECT {', '.join(cols)} FROM detections WHERE id IN ({marks})",
        conn, params=list(ids))
    known = set(df["id"])
    return df.set_index("id").loc[[i for i in ids if i in known]].reset_index()


def save_reviews(conn, changes, by=""):
    """changes: list of (detection_id, true_label or None). A label equal to the model's
    guess is stored as "confirmed", another one as "corrected", None clears the review.
    The model's original guess stays in `predicted`. Returns rows saved."""
    for det_id, label in changes:
        if label is not None and label not in MATERIALS:
            raise ValueError(f"unknown material: {label!r}")
    store = core_store.ConnStore(conn)
    for det_id, label in changes:
        services.review(store, det_id, None if label is None else "corrected", label, by=by)
    return len(changes)


def review_detection(conn, det_id, status, label=None, note="", by=""):
    """One review answer: confirmed, corrected (with label), ambiguous, or None to clear."""
    return services.review(core_store.ConnStore(conn), det_id, status, label, note, by)


def confusion(conn, start=None):
    """Reviewed items: true material (rows) vs the bin it was sent to (columns)."""
    where, params = _where(start)
    extra = "AND" if where else "WHERE"
    rows = conn.execute(
        f"SELECT true_label, sent_to_bin, COUNT(*) FROM detections {where} "
        f"{extra} true_label IS NOT NULL GROUP BY true_label, sent_to_bin", params).fetchall()
    table = pd.DataFrame(0, index=MATERIALS, columns=BIN_ORDER)
    for true_label, sent, n in rows:
        if sent not in table.columns:
            table[sent] = 0
        table.loc[true_label, sent] = n
    table.index.name = "True material"
    table.columns.name = "Sent to bin"
    return table


def accuracy_by_material(table):
    """From the confusion() table: per true material, how many were checked and how many
    of those reached the right bin."""
    rows = [(m, int(table.loc[m].sum()), int(table.loc[m, m])) for m in MATERIALS]
    df = pd.DataFrame(rows, columns=["material", "reviewed", "correct"])
    return df[df["reviewed"] > 0].assign(rate=lambda d: d["correct"] / d["reviewed"])


# -------------------------------------------------------- history and audit
SORT_LABELS = services.SORT_STATUSES
EVENT_LABELS = services.EVENT_KINDS


def history(conn, start=None, end=None, material=None, review=None, limit=500):
    """Detections for the History page, newest first. review: None (all), 'unreviewed',
    'flagged', 'reviewed', 'corrected', 'ambiguous'."""
    where, params = _where(start, end)
    parts = [where[6:]] if where else []
    if material:
        parts.append("(predicted = ? OR sent_to_bin = ?)")
        params += (material, material)
    parts.append({None: "1 = 1",
                  "unreviewed": "review_status IS NULL AND true_label IS NULL",
                  "flagged": "needs_review = 1",
                  "reviewed": "true_label IS NOT NULL",
                  "corrected": "true_label IS NOT NULL AND true_label != predicted",
                  "ambiguous": "review_status = 'ambiguous'"}[review])
    df = pd.read_sql_query(
        "SELECT id, uid, ts, source, predicted, confidence, sent_to_bin, needs_review, "
        "review_status, true_label, sort_status FROM detections WHERE "
        + " AND ".join(parts) + " ORDER BY id DESC LIMIT ?", conn, params=(*params, limit))
    df["ts"] = pd.to_datetime(df["ts"], format=TS_FORMAT)
    return df


def detection(conn, det_id):
    cur = conn.execute("SELECT * FROM detections WHERE id = ?", (int(det_id),))
    row = cur.fetchone()
    if row is None:
        return None
    item = dict(zip([d[0] for d in cur.description], row))
    item["probs"] = json.loads(item["probs"]) if item.get("probs") else None
    return item


def events_for(conn, uid):
    df = pd.read_sql_query("SELECT ts, kind, detail, source FROM events WHERE detection_uid = ? "
                           "ORDER BY id", conn, params=(uid,))
    df["ts"] = pd.to_datetime(df["ts"], format=TS_FORMAT)
    return df


def review_log(conn, det_id=None, limit=200):
    where = "WHERE r.detection_id = ?" if det_id is not None else ""
    params = (int(det_id), limit) if det_id is not None else (limit,)
    df = pd.read_sql_query(
        "SELECT r.ts, r.detection_id, d.uid, d.predicted, r.old_label, r.new_label, r.status, "
        f"r.note, r.by_user FROM review_log r LEFT JOIN detections d ON d.id = r.detection_id "
        f"{where} ORDER BY r.id DESC LIMIT ?", conn, params=params)
    df["ts"] = pd.to_datetime(df["ts"], format=TS_FORMAT)
    return df


def errors(conn, limit=50):
    df = pd.read_sql_query("SELECT ts, source, detail, detection_uid FROM events "
                           "WHERE kind = 'error' ORDER BY id DESC LIMIT ?", conn, params=(limit,))
    df["ts"] = pd.to_datetime(df["ts"], format=TS_FORMAT)
    return df


def heartbeats(conn):
    cur = conn.execute("SELECT * FROM heartbeats")
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def model_metrics(conn, start=None):
    return metrics.from_db(conn, start)


def verified_dataset(conn, start=None, end=None):
    """Reviewed items with a true material, for future retraining. Ambiguous items are left
    out. audio_ref names the saved clip or simulator sample when one exists."""
    where, params = _where(start, end)
    extra = "AND" if where else "WHERE"
    df = pd.read_sql_query(
        "SELECT id, uid, ts, source, predicted, confidence, probs, sent_to_bin, true_label, "
        "review_status, review_note, reviewed_at, audio_ref FROM detections "
        f"{where} {extra} true_label IS NOT NULL ORDER BY id", conn, params=params)
    df.insert(df.columns.get_loc("true_label") + 1, "model_was_right",
              df["true_label"] == df["predicted"])
    return df


# ------------------------------------------------------------------- alerts
def alerts(conn, start=None, limit=500):
    params, where = (), ""
    if start:
        where, params = "WHERE opened_ts >= ?", (start,)
    df = pd.read_sql_query(f"SELECT * FROM alerts {where} ORDER BY id DESC LIMIT ?", conn,
                           params=(*params, limit))
    for col in ("opened_ts", "acknowledged_ts", "started_ts", "resolved_ts"):
        df[col] = pd.to_datetime(df[col], format=TS_FORMAT, errors="coerce")
    return df


def notifications(conn, start=None, limit=500):
    params, where = (), ""
    if start:
        where, params = "WHERE ts >= ?", (start,)
    df = pd.read_sql_query(
        "SELECT id, ts, alert_id, kind, bin, percent, severity, by_user, status, attempts, "
        f"error, delivered_ts FROM notifications {where} ORDER BY id DESC LIMIT ?", conn,
        params=(*params, limit))
    df["ts"] = pd.to_datetime(df["ts"], format=TS_FORMAT)
    return df


# --------------------------------------------------------------------- bins
def bin_state(conn):
    cur = conn.execute("SELECT * FROM bin_state")
    cols = [d[0] for d in cur.description]
    return {r[0]: dict(zip(cols, r)) for r in cur.fetchall()}


def collections(conn, start=None, limit=500):
    params, where = (), ""
    if start:
        where, params = "WHERE completed_ts >= ?", (start,)
    df = pd.read_sql_query(f"SELECT * FROM collections {where} ORDER BY id DESC LIMIT ?",
                           conn, params=(*params, limit))
    for col in ("started_ts", "completed_ts"):
        df[col] = pd.to_datetime(df[col], format=TS_FORMAT, errors="coerce")
    return df


MIN_TREND_READINGS = 4        # an estimate needs at least this many readings ...
MIN_TREND_MINUTES = 30        # ... spread over at least this long, since the last emptying


def bin_analytics(conn, start=None, alert_percent=80):
    """Per bin: readings, average and peak fullness, emptying count and average time between
    emptying, and an ESTIMATE of hours until the alert level (only when the readings since
    the last emptying rise steadily). Empty DataFrame when there are no readings."""
    lv = levels(conn, start)
    lv = lv[lv["kind"] == "LEVEL"]
    col = collections(conn, start)
    rows = []
    for name in BIN_ORDER:
        mine = lv[lv["bin"] == name]
        done = col[col["bin"] == name].sort_values("completed_ts")
        if mine.empty and done.empty:
            continue
        gaps = done["completed_ts"].diff().dt.total_seconds().dropna() / 3600
        last_empty = done["completed_ts"].max() if not done.empty else pd.NaT
        since = mine[mine["ts"] > last_empty] if pd.notna(last_empty) else mine
        rate = eta = None
        if len(since) >= MIN_TREND_READINGS:
            span = (since["ts"].max() - since["ts"].min()).total_seconds() / 60
            if span >= MIN_TREND_MINUTES:
                hours = (since["ts"] - since["ts"].min()).dt.total_seconds() / 3600
                h, p = hours.to_numpy(), since["percent"].to_numpy(dtype=float)
                slope = ((h - h.mean()) * (p - p.mean())).sum() / ((h - h.mean()) ** 2).sum()
                if slope > 0.1:                        # percent per hour, clearly rising
                    rate = float(slope)
                    current = float(p[-1])
                    eta = max(0.0, (alert_percent - current) / rate) if current < alert_percent else 0.0
        rows.append({"bin": name, "readings": len(mine),
                     "average": float(mine["percent"].mean()) if len(mine) else None,
                     "peak": int(mine["percent"].max()) if len(mine) else None,
                     "emptied": len(done),
                     "hours_between_emptying": float(gaps.mean()) if len(gaps) else None,
                     "last_emptied": last_empty,
                     "fill_rate_per_hour": rate, "hours_to_alert_estimate": eta})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ reports
EXPORTS = {        # name -> (table, time column)
    "Detection history": ("detections", "ts"),
    "Audit events": ("events", "ts"),
    "Review history": ("review_log", "ts"),
    "Bin fullness history": ("bin_levels", "ts"),
    "Bin emptying records": ("collections", "completed_ts"),
    "Alert history": ("alerts", "opened_ts"),
    "Telegram delivery log": ("notifications", "ts"),
}


def report_summary(conn, start, end):
    return reports.summary(conn, start, end)


def report_text(conn, start, end, title="3RHYTHM REPORT", label=""):
    """The Telegram report format, for any date range."""
    s = reports.summary(conn, start, end)
    lines = [title, label, "", f"Total detections: {s['total']}"]
    lines += [f"{b.title()}: {s['by_bin'][b]}" for b in ("plastic", "metal", "glass", "paper")]
    lines += [f"Rejected: {s['by_bin']['reject']}", "",
              f"Bins requiring attention: {len(s['attention'])}",
              f"Full-bin alerts: {s['alerts']}",
              f"Completed emptying operations: {s['emptied']}",
              f"Items reviewed by an admin: {s['reviewed']} ({s['corrected']} corrected)"]
    return "\n".join(lines)


def export(conn, name, start=None, end=None):
    table, col = EXPORTS[name]
    parts, params = [], []
    if start:
        parts.append(f"{col} >= ?")
        params.append(start)
    if end:
        parts.append(f"{col} < ?")
        params.append(end)
    where = ("WHERE " + " AND ".join(parts)) if parts else ""
    return pd.read_sql_query(f"SELECT * FROM {table} {where} ORDER BY id", conn, params=params)


def daily_counts(conn, start=None, end=None):
    """Detections per day and bin (rows = days)."""
    where, params = _where(start, end)
    df = pd.read_sql_query(f"SELECT substr(ts, 1, 10) AS day, sent_to_bin, COUNT(*) AS n "
                           f"FROM detections {where} GROUP BY day, sent_to_bin", conn,
                           params=params)
    if df.empty:
        return pd.DataFrame(columns=BIN_ORDER)
    wide = df.pivot(index="day", columns="sent_to_bin", values="n").fillna(0).astype(int)
    return wide.reindex(columns=[b for b in BIN_ORDER if b in wide.columns] +
                        [b for b in wide.columns if b not in BIN_ORDER])
