"""Impact tab: what was recovered and how performance develops. Counts are measured;
anything worked out from a sample is labelled as an estimate."""
import pandas as pd
import streamlit as st

import echobin_db as db
import theme
import ui
from charts import echo_chart

MIN_CHECKED = 10       # fewer checked items than this give no useful estimate


def show(conn, period):
    s = db.summary(conn, period.start)
    ever = conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0]
    checked, rate = s["reviewed_sorted"], s["sorted_correct_rate"]
    if checked >= MIN_CHECKED:
        estimate = f"≈ {round(s['sorted'] * rate)}"
        note = f"{ui.pct(rate)} of {checked} checked items were in the right bin"
    else:
        estimate = None
        note = f"Needs {MIN_CHECKED} checked items from material bins, {checked} so far"
    ui.kpis([
        ("Items processed", ever, "All time", "Measured"),
        ("Sent to material bins", s["sorted"], period.name, "Measured"),
        ("Recovered in the right bin", estimate, note, "Estimate"),
        ("Held back for checking", s["rejected"], period.name, "Measured"),
    ])
    st.caption("Weight and CO₂ savings are not shown: the system does not weigh items, so any "
               "figure would be a guess.")

    wide = db.material_timeline(conn, period.start, period.bucket)
    with st.container(key="card_mattime"):
        st.subheader("Material distribution over time")
        if wide.empty:
            st.caption("No items in this period.")
        else:
            bc = theme.bin_colors()
            echo_chart(wide.rename(columns={"reject": "rejected"}), key="mattime", stacked=True,
                       height=300, colors=[bc.get(c, theme.colors()["accent"]) for c in wide.columns])

    with st.container(key="card_trend"):
        st.subheader("Sorting performance trend")
        if wide.empty:
            st.caption("No items in this period.")
            return
        total = wide.sum(axis=1)
        trend = pd.DataFrame({"Sorted into a material bin":
                              (1 - wide["reject"] / total.where(total > 0)) * 100})
        verified = db.verified_timeline(conn, period.start, period.bucket)
        if not verified.empty:
            trend["Verified accuracy"] = verified * 100
        echo_chart(trend, key="trend", kind="line", percent=True, height=280,
                   colors=[theme.colors()["accent"], theme.colors()["text"]])
        if verified.empty:
            st.caption("A verified accuracy line appears here once items have been checked in the "
                       "Review tab.")
