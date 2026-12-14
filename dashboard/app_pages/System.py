"""System: is data arriving, and what needs a look."""
import streamlit as st

import alert_stats
import auth
import data
import shell
import telemetry
import theme
import ui

auth.require_login(auth.SYSTEM_PAGE)


def body():
    source, conn = theme.data_source(), data.connect()
    try:
        parts = telemetry.components(conn, source, data.files())
        found = telemetry.issues(conn, source, alert_stats.summary(data.alerts()))
    finally:
        conn.close()
    left, right = st.columns([1.5, 1], gap="small")
    with left, ui.panel("components", "Connections and sensors", height="stretch"):
        ui.rows([(f"{ui.dot(state)}{ui.esc(name)}", ui.esc(words), f"<span>{ui.esc(detail)}</span>")
                 for name, state, words, detail in parts])
        st.caption(f"Green means data arrived within the last {ui.STALE_SECONDS // 60} minutes. "
                   "Grey means there is no evidence either way.")
    with right, ui.panel("issues", "Needs attention", height="stretch"):
        if found:
            ui.rows([(f"{ui.dot(state)}<span>{ui.esc(text)}</span>", "", "") for state, text in found])
        else:
            st.caption("No problems found in the data received so far.")


shell.show("System", "What is connected, judged only by data that really arrived", body, period=False)
