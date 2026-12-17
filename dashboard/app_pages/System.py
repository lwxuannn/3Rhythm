"""System: is every part of 3Rhythm working right now, judged by fresh news only.

Each component reports a heartbeat through echobin_core/services.py. A component that went
quiet becomes Stale and then Offline; one that never reported is Unknown; one that cannot
exist in this setup (no ESP32 in the simulator) says Not available."""
import time

import streamlit as st

import alert_stats
import auth
import data
import shell
import telemetry
import theme
import ui
from echobin_core import health

auth.require_login(auth.SYSTEM_PAGE)


def components(source):
    rows = data.get("heartbeats")
    # Heartbeats hold epoch seconds, so ages are right in any time zone. On the website the
    # copy stops updating while the simulator sleeps, and its parts turn Stale, not "Online".
    found = health.overview(rows, now=time.time(), mode="simulator" if theme.from_simulator() else "hardware")
    ok, detail = data.database_check()
    for item in found:
        if item["component"] == "database":
            if not ok:
                item.update(status="error", error=detail, detail="")
            elif item["status"] != "error":
                item.update(status="online", detail=f"Checked just now: {detail}")
    items = []
    if source:
        items.append((f"{ui.dot('ok' if source.get('ok') else 'warn')}"
                      f"{'Simulator' if theme.from_simulator() else 'Hardware'} link",
                      "Connected" if source.get("ok") else "Not reachable",
                      f"<span>{ui.esc(source.get('message') or 'Last answer ' + source.get('sim_time', '')[11:])}"
                      "</span>"))
    for c in found:
        age = f"Last news {ui.human_age(c['age'])}" if c["age"] is not None else ""
        detail = c["error"] or c["detail"]
        items.append((f"{ui.dot(ui.HEALTH_STATE[c['status']])}{ui.esc(c['label'])}",
                      ui.esc(health.LABELS[c["status"]]),
                      f"<span>{ui.esc(detail)}</span>" + (f"<span>{age}</span>" if age else "")))
    return items, bool(rows)


def body():
    source = theme.data_source()
    items, any_beat = components(source)
    left, right = st.columns([1.5, 1], gap="small")
    with left, ui.panel("components", "Components", height="stretch"):
        ui.rows(items)
        st.caption("Online: news within its timeout. Stale: quiet for longer. Offline: quiet for "
                   "3x the timeout, or its reporting program stopped. Unknown: never reported. "
                   "Not available: not part of this setup.")
        if not any_beat:
            st.caption("No component has reported yet. Older simulators and laptop scripts do not "
                       "send heartbeats; the evidence below is worked out from the data instead.")
    conn = data.connect()
    try:
        parts = telemetry.components(conn, source, data.files())
        found = telemetry.issues(conn, source, alert_stats.summary(data.alerts()))
    finally:
        conn.close()
    with right, ui.panel("issues", "Needs attention", height="stretch"):
        if found:
            ui.rows([(f"{ui.dot(state)}<span>{ui.esc(text)}</span>", "", "") for state, text in found])
        else:
            st.caption("No problems found in the data received so far.")
    with ui.panel("evidence", "Evidence from the data"):
        ui.rows([(f"{ui.dot(state)}{ui.esc(name)}", ui.esc(words), f"<span>{ui.esc(detail)}</span>")
                 for name, state, words, detail in parts])
    with ui.panel("errors", "Service errors"):
        errors = data.get("errors", 50)
        if errors.empty:
            st.caption("No service errors recorded.")
        else:
            st.dataframe(errors.rename(columns={"ts": "Time", "source": "Component",
                                                "detail": "Error", "detection_uid": "Detection"}),
                         hide_index=True, column_config={
                             "Time": st.column_config.DatetimeColumn(format="D MMM, HH:mm:ss")},
                         alt="Most recent service errors")


shell.show("System", "Which parts of 3Rhythm are working, judged only by fresh news", body,
           period=False)
