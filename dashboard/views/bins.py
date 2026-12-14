"""Bins tab: the five compartments, their history and full-bin alerts."""
import streamlit as st

import echobin_db as db
import theme
import ui
from charts import echo_chart


def cards(levels):
    out = []
    for name in db.BIN_ORDER:
        info = levels.get(name)
        state, words, percent = ui.bin_status(info)
        sub = (f"{info['distance_mm']} mm to contents<br>Updated {ui.age(info['ts'])}" if info
               else "Waiting for the first sensor reading")
        out.append(f'<div class="eb-bin {state}"><div class="eb-bin-name">{ui.swatch(name)}'
                   f'{name.title()}</div>'
                   f'<div class="eb-bin-pct">{"—" if percent is None else f"{percent}%"}</div>'
                   f'{ui.meter(percent, theme.bin_colors()[name], line=True)}'
                   f'<div class="eb-status">{ui.dot(state)}{words}</div>'
                   f'<div class="eb-sub">{sub}</div></div>')
    st.html(f'<div class="eb-bins">{"".join(out)}</div>')


def show(conn, period, levels):
    cards(levels)
    st.caption(f"In the order they are built, left to right. The mark on each bar is the "
               f"{ui.FULL_PERCENT}% alert level. A bin only shows a value once its distance sensor "
               "has been calibrated, or once its slider moves in the simulator.")

    left, right = st.columns([1.7, 1], gap="small")
    with left, st.container(key="card_history", height="stretch"):
        st.subheader("Fullness history")
        hist = db.level_history(conn, period.start, period.bucket)
        if hist.empty:
            st.caption("No readings in this period.")
        else:
            bc = theme.bin_colors()
            echo_chart(hist.rename(columns=str.title), key="history", kind="line", percent=True,
                       height=300, colors=[bc.get(c, theme.colors()["accent"]) for c in hist.columns])
            st.caption("A fall back towards 0% means somebody emptied that bin.")
    with right, st.container(key="card_fullalerts", height="stretch"):
        st.subheader("Full-bin alerts")
        alerts = db.full_alerts(conn, 20)
        if alerts.empty:
            st.caption(f"No bin has reached {ui.FULL_PERCENT}% yet.")
        else:
            alerts["bin"] = alerts["bin"].str.title()
            st.dataframe(alerts.rename(columns={"ts": "Time", "bin": "Bin",
                                                "percent": "Fullness (%)"}),
                         hide_index=True, width="stretch", height=300)
