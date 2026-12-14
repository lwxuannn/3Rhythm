"""System tab: is data arriving, and what needs a look."""
import streamlit as st

import telemetry
import ui


def show(conn, source, files, alert_summary):
    left, right = st.columns([1.5, 1], gap="small")
    with left, st.container(key="card_components", height="stretch"):
        st.subheader("Components")
        ui.rows([f'<div class="eb-row"><span class="name">{ui.dot(state)}{ui.esc(name)}</span>'
                 f'<span class="val">{ui.esc(words)}</span>'
                 f'<small class="wide">{ui.esc(detail)}</small></div>'
                 for name, state, words, detail in telemetry.components(conn, source, files)])
    with right, st.container(key="card_issues", height="stretch"):
        st.subheader("Needs attention")
        found = telemetry.issues(conn, source, alert_summary)
        if not found:
            st.caption("No problems found in the data received so far.")
        else:
            ui.rows([f'<div class="eb-row"><span class="name wide" style="font-weight:500">'
                     f'{ui.dot(state)}<span>{ui.esc(text)}</span></span></div>'
                     for state, text in found])
    st.caption(f"Green means data arrived within the last {ui.STALE_SECONDS // 60} minutes. Grey "
               "means there is no evidence either way.")
