"""The frame of an admin page: header, period and live controls, and a body that refreshes
by itself without reloading the rest of the page.

Live updates: the page body is a Streamlit fragment with run_every, so only the body runs
again (every 3 s by default) while the browser tab is connected; the header, menu and controls
stay as they are. Each run reads the database (cheap when nothing changed, see data.py) and
nothing else: no alert is decided and no message is sent from here."""
import sqlite3
import time
from datetime import datetime

import streamlit as st

import data
import theme
import ui


LIVE_SECONDS = 3            # how often the live parts of a page read the latest data
DEFAULTS = {"dashboard_period": "24 hours", "live_mode": True, "refresh_every": LIVE_SECONDS}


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


def _clock(epoch):
    return datetime.fromtimestamp(epoch).strftime("%I:%M:%S %p").lstrip("0")


def indicator(every, paused_note=None):
    """LIVE / not live, when the data was last read SUCCESSFULLY, and how often it updates.
    The time is the last successful read, not the last attempt, so a page never claims to be
    live while its reads fail."""
    live = st.session_state.get("live") or {}
    src = theme.data_source()
    last_ok = live.get("last_ok")
    where = ("the simulator" if theme.from_simulator() else
             "the real hardware" if src else "the database")
    if live.get("ok"):
        head = ("ok", f"LIVE · Connected to {where}") if every else ("", f"Connected to {where}")
    elif last_ok:
        head = ("bad", f"Not live · {where.capitalize()} cannot be reached right now")
    else:
        head = ("bad", f"Not live · No data received from {where} yet")
    items = [head]
    if last_ok:
        age = time.time() - last_ok
        text = f"Last updated {_clock(last_ok)}"
        if not live.get("ok"):
            text += f" ({ui.human_age(age)}, may be out of date)"
        items.append(("", text))
    if every:
        items.append(("", f"Updating automatically every {every} s"))
    else:
        items.append(("", paused_note or "Live updates off"))
    st.html('<div class="eb-source">' + "".join(
        f"<span>{ui.dot(state) if state else ''}{ui.esc(text)}</span>" for state, text in items)
        + "</div>")
    if not live.get("ok") and live.get("error") and not (src and not src.get("ok")):
        # (a simulator that cannot be reached has its own notice: theme.source_notice)
        st.warning(f"**Showing the last data that could be read.** {live['error']}. "
                   "The page tries again by itself.", icon=":material/sync_problem:")


def _body_safely(body):
    try:
        body()
    except (sqlite3.Error, OSError) as exc:
        st.warning(f"**This part could not be read right now** ({type(exc).__name__}). It is "
                   "shown again as soon as the database answers.", icon=":material/sync_problem:")


def show(title, subtitle, body, *, period=True, live=True, paused_note=None):
    """Draws the page. `body` runs again on every refresh, on its own. With live=False the
    page stays still (the review page, so nothing moves while somebody is working)."""
    theme.page_header(title, subtitle)
    every = _controls(period, live)
    if not live:
        paused_note = paused_note or "This page stays still while you work"

    @st.fragment(run_every=every)
    def refreshing():
        data.refresh()
        indicator(every, paused_note)
        theme.source_notice()
        _body_safely(body)

    refreshing()
