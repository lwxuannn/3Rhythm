"""The frame of an admin page: header, period and live controls, and a body that refreshes
by itself without reloading the rest of the page."""
from datetime import datetime

import streamlit as st

import data
import theme
import ui


DEFAULTS = {"dashboard_period": "24 hours", "live_mode": True, "refresh_every": 5}


def _restore():
    """Streamlit forgets a control's value when a page without that control is shown, so the
    admin's choices are also kept in st.session_state["kept"]."""
    kept = st.session_state.setdefault("kept", dict(DEFAULTS))
    for key in DEFAULTS:
        if st.session_state.get(key) is not None:
            kept[key] = st.session_state[key]
        st.session_state[key] = kept[key]


def _controls(with_period, with_live):
    """Period and live controls. Returns the seconds between updates, or None."""
    _restore()
    every = st.session_state["refresh_every"] if st.session_state["live_mode"] else None
    with st.container(key="toolbar", horizontal=True, vertical_alignment="center", gap="small"):
        if with_period:
            st.segmented_control("Period", list(data.PERIODS), key="dashboard_period",
                                 required=True, label_visibility="collapsed")
        if not with_live:
            return None
        with st.popover(f"Live, every {every} s" if every else "Live updates off",
                        icon=":material/sync:" if every else ":material/sync_disabled:",
                        key="live_menu"):
            st.toggle("Update by itself", key="live_mode")
            st.slider("Seconds between updates", 3, 60, key="refresh_every", disabled=not every)
        if not every:
            st.button("Refresh", key="refresh_now", icon=":material/refresh:")
    return every


def _status():
    """Where the data comes from and when it last arrived."""
    src = theme.data_source()
    if not src:
        items = [("", "Reading files from echobin_host.py"),
                 ("", f"Checked {datetime.now():%H:%M:%S}")]
    else:
        updated = (f"Last update {src['sim_time'][11:]}" if src.get("sim_time")
                   else "No data received yet")
        items = [("ok", "Connected to the simulator") if src.get("ok") else
                 ("warn", "Simulator needs an update") if src.get("state") == "not_ready" else
                 ("warn", "Waiting for the simulator"), ("", updated)]
    st.html('<div class="eb-source">' + "".join(
        f"<span>{ui.dot(state) if state else ''}{ui.esc(text)}</span>" for state, text in items)
        + "</div>")


def show(title, subtitle, body, *, period=True, live=True):
    """Draws the page. `body` runs again on every refresh, on its own. With live=False the
    page stays still (the review page, so nothing moves while somebody is working)."""
    theme.page_header(title, subtitle)
    every = _controls(period, live)

    @st.fragment(run_every=every)
    def refreshing():
        data.refresh()
        _status()
        theme.source_notice()
        body()

    refreshing()
