"""Bins: the five compartments now, their history and full-bin readings."""
import pandas as pd
import streamlit as st

import auth
import data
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


shell.show("Bins", "How full each compartment is, and how it got there", body)
