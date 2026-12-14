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

auth.require_login(auth.PERFORMANCE_PAGE)

MIN_CHECKED = 10       # fewer checked items than this give no useful estimate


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
