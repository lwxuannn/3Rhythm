"""Bins: the five compartments now, their history and full-bin readings."""
import pandas as pd
import streamlit as st

import auth
import data
import echobin_db as db
import shell
import theme
import ui
from charts import chart

auth.require_login(auth.BINS_PAGE)


def body():
    period = data.period()
    with ui.panel("bins", "Levels now"):
        ui.bin_levels(data.get("latest_levels"), distance=True)
        st.caption("Left to right, as built. A bin shows a value once its distance sensor is calibrated, or "
                   "once its slider moves in the simulator.")

    left, right = st.columns([1.75, 1], gap="small")
    with left, ui.panel("history", "Fullness over time", height="stretch"):
        hist = data.get("level_history", period.start, period.bucket)
        if hist.empty:
            st.caption("No readings in this period.")
        else:
            bc = theme.bin_colors()
            chart(hist.rename(columns=str.title), key="history", kind="line", percent=True,
                  height=310, threshold=ui.FULL_PERCENT,
                  colors=[bc.get(c, theme.colors()["accent"]) for c in hist.columns],
                  alt="Average fullness of each bin over time")
            st.caption(f"The dashed line is the {ui.FULL_PERCENT}% alert level. A drop towards 0% means "
                       "somebody emptied that bin.")
    with right, ui.panel("full", "Full-bin readings", height="stretch"):
        found = data.get("full_alerts", 20)
        if found.empty:
            st.caption(f"No bin has reached {ui.FULL_PERCENT}% yet.")
        else:
            found["bin"] = found["bin"].str.title()
            found["ts"] = pd.to_datetime(found["ts"])
            st.dataframe(found, hide_index=True, column_config={
                "ts": st.column_config.DatetimeColumn("Time", format="D MMM, HH:mm"), "bin": "Bin",
                "percent": st.column_config.NumberColumn("Fullness", format="%d%%")},
                alt="Times a bin reached the alert level")


    left, right = st.columns([1.2, 1], gap="small")
    with left, ui.panel("analytics", "Bin analytics", height="stretch"):
        stats = data.get("bin_analytics", period.start, ui.FULL_PERCENT)
        states = data.get("bin_state")
        if stats.empty:
            st.caption("No readings in this period.")
        else:
            def h(x):
                return "—" if x is None or pd.isna(x) else f"{x:.1f} h"
            st.dataframe(pd.DataFrame({
                "Bin": stats["bin"].str.title(),
                "Now": pd.to_numeric(stats["bin"].map(
                    lambda b: states.get(b, {}).get("percent")), errors="coerce"),
                "Before": pd.to_numeric(stats["bin"].map(
                    lambda b: states.get(b, {}).get("prev_percent")), errors="coerce"),
                "Average": stats["average"].round(0), "Peak": stats["peak"],
                "Emptied": stats["emptied"],
                "Between emptying": stats["hours_between_emptying"].map(h),
                "Full in (estimate)": stats["hours_to_alert_estimate"].map(h)}),
                hide_index=True, column_config={
                    c: st.column_config.NumberColumn(format="%d%%")
                    for c in ("Now", "Before", "Average", "Peak")},
                alt="Per bin: current, previous, average and peak fullness, emptying count and "
                    "estimated time until full")
            busiest = stats.sort_values("emptied", ascending=False).iloc[0]
            if busiest["emptied"]:
                st.caption(f"Emptied most often: {busiest['bin'].title()} "
                           f"({int(busiest['emptied'])} times in this period).")
            st.caption(f"“Full in” is an estimate from the readings since the last emptying, "
                       f"shown only when at least {db.MIN_TREND_READINGS} readings over "
                       f"{db.MIN_TREND_MINUTES} minutes rise steadily. It is not a measurement.")
    with right, ui.panel("emptying", "Emptying history", height="stretch"):
        done = data.get("collections", period.start)
        if done.empty:
            st.caption("No bin was emptied in this period.")
        else:
            st.dataframe(pd.DataFrame({
                "Emptied": done["completed_ts"], "Bin": done["bin"].str.title(),
                "Before": done["percent_before"], "After": done["percent_after"],
                "Worker": done["worker"].replace("", "—"),
                "How": done["method"].map({"sensor": "Sensor reading",
                                           "manual": "Marked in dashboard"}),
                "Alert": done["alert_id"]}), hide_index=True, column_config={
                    "Emptied": st.column_config.DatetimeColumn(format="D MMM, HH:mm"),
                    "Before": st.column_config.NumberColumn(format="%d%%"),
                    "After": st.column_config.NumberColumn(format="%d%%")},
                alt="Every time a bin was emptied")


shell.show("Bins", "How full each compartment is, and how it got there", body)
