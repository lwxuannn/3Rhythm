"""Performance: how well items are sorted over time. Counts are measured; anything worked out
from a sample is called an estimate."""
import pandas as pd
import streamlit as st

import auth
import data
import shell
import theme
import ui
from charts import chart
from echobin_core.config import settings

auth.require_login(auth.PERFORMANCE_PAGE)

MIN_CHECKED = 10       # fewer checked items than this give no useful estimate


def _fmt(x):
    return "—" if x is None else f"{x * 100:.0f}%"


def model_quality(period):
    """Precision, recall and F1 of the model's top guess, from verified items only."""
    m = data.get("model_metrics", period.start)
    with ui.panel("model", "Model quality on verified items"):
        if not m["n"]:
            st.caption("Shown once items from this period are reviewed. Unreviewed items never "
                       "count, so nothing is assumed to be right.")
            return
        if not m["enough"]:
            st.warning(f"Only {m['n']} verified items in this period; at least "
                       f"{settings.min_verified} are needed before these numbers mean much.",
                       icon=":material/info:")
        ui.kpis([("Verified items", m["n"], f"{m['incorrect']} guessed wrong"),
                 ("Guess accuracy", _fmt(m["accuracy"]), "Top guess = true material",
                  "The model's top guess against the true material, before the reject rule.")])
        st.dataframe(pd.DataFrame([
            {"Material": c.title(), "Precision": _fmt(v["precision"]), "Recall": _fmt(v["recall"]),
             "F1": _fmt(v["f1"]), "Verified items": v["support"], "Guessed": v["predicted"]}
            for c, v in m["per_class"].items()]), hide_index=True,
            alt="Precision, recall and F1 per material, from verified items")
        st.caption("Precision: of the items guessed as this material, the share that were. "
                   "Recall: of the items that were this material, the share guessed right. "
                   "Model confidence is not the same as measured accuracy.")
        if m["common_mistakes"]:
            st.caption("Most common mistakes: " + "; ".join(
                f"{t} heard as {p} ({n})" for t, p, n in m["common_mistakes"][:3]) + ".")


def body():
    period = data.period()
    s = data.get("summary", period.start)
    checked, rate = s["reviewed_sorted"], s["sorted_correct_rate"]
    if checked >= MIN_CHECKED:
        estimate = f"About {round(s['sorted'] * rate)}"
        note = f"{ui.pct(rate)} of {checked} checked items, rejected ones left out"
    else:
        estimate, note = None, f"Needs {MIN_CHECKED} checked items, {checked} so far"
    ui.kpis([
        ("Items detected", s["total"], f"{data.get('summary')['total']} all time"),
        ("Classified", s["sorted"], "Sent to a material bin"),
        ("In the right bin, estimate", estimate, note,
         "Items sent to material bins, multiplied by the share of checked items that belonged there."),
        ("Rejected", s["rejected"], "Held back for checking"),
    ])

    wide = data.get("material_timeline", period.start, period.bucket)
    with ui.panel("mattime", "Materials over time"):
        if wide.empty:
            st.caption("No items in this period.")
        else:
            bc = theme.bin_colors()
            chart(wide.rename(columns=lambda c: "Rejected" if c == "reject" else c.title()),
                  key="mattime", height=290, alt="Items over time, split by the bin they went to",
                  colors=[bc.get(c, theme.colors()["accent"]) for c in wide.columns])

    left, right = st.columns(2, gap="small")
    with left, ui.panel("trend", "Rejection and verified accuracy", height="stretch"):
        if wide.empty:
            st.caption("No items in this period.")
        else:
            total = wide.sum(axis=1)
            trend = pd.DataFrame({"Rejected": wide["reject"] / total.where(total > 0) * 100})
            verified = data.get("verified_timeline", period.start, period.bucket)
            if not verified.empty:
                trend["Verified accuracy"] = verified * 100
            chart(trend, key="trend", kind="line", percent=True, height=270,
                  colors=[theme.bin_colors()["reject"], theme.colors()["accent"]],
                  alt="Share of items rejected and verified accuracy over time")
            if verified.empty:
                st.caption("A verified accuracy line appears once items from this period are "
                           "checked in Review.")
    with right, ui.panel("confidence", "Model confidence", height="stretch"):
        hist = data.get("confidence_histogram", period.start)
        if not hist.sum():
            st.caption("No items in this period.")
        else:
            chart(hist.rename("Items").rename(index=lambda x: x.replace("00-", "0-")), key="confidence", height=270,
                  alt="Number of items per confidence range")
            st.caption("Items below the threshold (40% unless changed) are rejected.")

    model_quality(period)

    cm = data.get("confusion", period.start)
    if cm.values.sum():
        with ui.panel("confusion", "Where checked items ended up"):
            st.dataframe(cm.rename(index=str.title, columns=str.title),
                         alt="True material of checked items against the bin they were sent to")
            st.caption("Rows are the true material, columns the bin. An item was sorted correctly "
                       "where both names match.")
    st.caption("Weight and CO₂ savings are not shown. The system does not weigh items, so any "
               "figure would be a guess.")


shell.show("Performance", "How well items are recognised, and how that changes", body)
