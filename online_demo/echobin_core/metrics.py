"""
Model performance from VERIFIED records only.

A record counts only when an administrator gave it a true material (review status confirmed
or corrected). Unreviewed and ambiguous items never count, so an unchecked guess is never
treated as correct. Below settings.min_verified records the numbers are marked unreliable.

This measures the model's top guess (`predicted`) against the true material. Whether the
item reached the right bin also depends on the 40% reject rule; that is the dashboard's
"verified accuracy" (echobin_db.summary).
"""
from echobin_core.config import MATERIALS, settings


def evaluate(pairs, classes=MATERIALS):
    """pairs: iterable of (predicted, true_label). Returns a dict with n, correct, accuracy,
    per_class {cls: {precision, recall, f1, support, predicted}}, confusion {true: {pred: n}},
    common_mistakes [(true, predicted, n)], enough (bool)."""
    pairs = [(p, t) for p, t in pairs if t in classes and p]
    labels = list(classes) + sorted({p for p, _ in pairs} - set(classes))
    confusion = {t: {p: 0 for p in labels} for t in classes}
    for p, t in pairs:
        confusion[t][p] += 1
    n = len(pairs)
    correct = sum(confusion[c][c] for c in classes)
    per_class = {}
    for c in classes:
        tp = confusion[c][c]
        predicted = sum(confusion[t][c] for t in classes)
        support = sum(confusion[c].values())
        precision = tp / predicted if predicted else None
        recall = tp / support if support else None
        f1 = (2 * precision * recall / (precision + recall)
              if precision and recall else (0.0 if precision == 0 or recall == 0 else None))
        per_class[c] = {"precision": precision, "recall": recall, "f1": f1,
                        "support": support, "predicted": predicted}
    mistakes = sorted(((t, p, k) for t, row in confusion.items() for p, k in row.items()
                       if p != t and k), key=lambda x: -x[2])
    return {"n": n, "correct": correct, "incorrect": n - correct,
            "accuracy": correct / n if n else None, "per_class": per_class,
            "confusion": confusion, "labels": labels, "common_mistakes": mistakes,
            "enough": n >= settings.min_verified}


def from_db(conn, start=None, end=None):
    sql = ("SELECT predicted, true_label FROM detections WHERE true_label IS NOT NULL "
           "AND COALESCE(review_status, 'corrected') != 'ambiguous'")
    params = []
    if start:
        sql += " AND ts >= ?"
        params.append(start)
    if end:
        sql += " AND ts < ?"
        params.append(end)
    return evaluate(conn.execute(sql, params).fetchall())
