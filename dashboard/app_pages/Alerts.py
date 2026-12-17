"""Alerts: the bin-full alert lifecycle (new, acknowledged, emptying in progress, resolved),
the actions an administrator can take, and the real delivery result of every Telegram message.

The alerts are decided by echobin_core/alerts.py in the laptop host or the simulator, never by
this page, so they happen whether or not anybody has the dashboard open. Data recorded before
the shared services existed only has telegram_alerts.csv; it is shown the old way."""
import pandas as pd
import streamlit as st

import alert_stats
import auth
import data
import shell
import theme
import ui
from echobin_core.alerts import STATUS_LABELS

auth.require_login(auth.ALERTS_PAGE)

KINDS = {"FULL": "Bin full", "REMINDER": "Reminder", "ACK": "Worker response", "EMPTIED": "Emptied",
         "RESOLVED": "Marked emptied", "REPORT": "Summary report"}
DELIVERY = {"sent": "Sent", "failed": "Failed", "pending": "Waiting to be sent",
            "not_configured": "Not sent: Telegram off", "expired": "Not sent: too late"}
STATE_DOT = {"new": "bad", "acknowledged": "warn", "in_progress": "warn", "resolved": "ok"}


def explain():
    src = theme.data_source()
    if not src:
        return "Messages the Telegram bot sent to the workers' group."
    if not theme.from_simulator():
        return "Alerts from the real bin sensors."
    if src.get("telegram"):
        return "The simulator runs the Telegram bot, so these messages were really sent."
    return ("Simulator alerts: full when a bin slider passes 80%, emptied when it goes back to 75% "
            "or lower. Telegram is off in the simulator, so no message was sent and nobody can "
            "press “I'm on it”.")


def waiting(episodes):
    open_now = episodes[episodes["emptied_at"].isna()]
    if open_now.empty:
        st.caption("Nothing is waiting. Every full bin has been emptied.")
        return
    items, now = [], pd.Timestamp.now()
    for r in open_now.itertuples():
        who = f"{r.worker} is on it" if r.worker else "Nobody has responded yet"
        if r.reminders:
            who += f", {r.reminders} reminder{'s' if r.reminders > 1 else ''}"
        items.append((f'{ui.dot("warn" if r.worker else "bad")}{ui.esc(r.bin.title())} bin',
                      f"Full since {ui.human_age((now - r.full_at).total_seconds())}",
                      f"<span>{ui.esc(who)}</span>"))
    ui.rows(items)


def minutes(x):
    return "—" if pd.isna(x) else f"{x:.1f}"


def averages(episodes):
    per_bin = episodes.groupby("bin")[["minutes_to_respond", "minutes_to_empty"]].mean()
    if per_bin.isna().all(axis=None):
        st.caption("Shown once a worker has responded or a full bin has been emptied.")
        return
    ui.rows([(f"{ui.swatch(r.Index)}{ui.esc(r.Index.title())}", "",
              f"<span>Somebody responded after <b>{minutes(r.minutes_to_respond)}</b></span>"
              f"<span>Emptied after <b>{minutes(r.minutes_to_empty)}</b></span>")
             for r in per_bin.dropna(how="all").itertuples()])


def legacy():
    """Data from before the shared services: only the bot's CSV log exists."""
    log = data.alerts()
    st.caption(explain() + " (Recorded before alerts were stored in the database.)")
    if log.empty:
        st.info("**No alerts yet.** Push a bin slider in the 3Rhythm Simulator above 80%."
                if theme.from_simulator() else
                "**No alerts yet.** They appear once echobin_host.py live or telegram_demo.py has "
                "sent its first message.", icon=":material/notifications:")
        return
    episodes = alert_stats.episodes(log)
    with ui.panel("waiting", "Waiting to be emptied"):
        waiting(episodes)
    s = alert_stats.summary(log)
    ui.kpis([
        ("Full alerts", s["full"], f"{s['reminders']} reminder{'' if s['reminders'] == 1 else 's'} after them"),
        ("Worker responses", s["responses"], "Pressed “I'm on it”"),
        ("Bins emptied", s["emptied"], "Back below the limit"),
        ("Failed messages", s["failed"], "Not accepted by Telegram"),
    ])
    if s["not_sent"]:
        st.caption(f"{s['not_sent']} rows are simulator alerts. No Telegram message was sent for "
                   "them, so they count neither as sent nor as failed.")
    with ui.panel("averages", "Average reaction time in minutes"):
        averages(episodes)

    with ui.panel("episodes", "Every time a bin became full"):
        st.dataframe(pd.DataFrame({
            "Bin": episodes["bin"].str.title(), "Full at": episodes["full_at"],
            "Worker": episodes["worker"].replace("", "—").fillna("—"),
            "Response (min)": episodes["minutes_to_respond"].map(minutes),
            "Emptied after (min)": episodes["minutes_to_empty"].map(minutes),
            "Reminders": episodes["reminders"]}), hide_index=True, column_config={
                "Full at": st.column_config.DatetimeColumn(format="D MMM YYYY, HH:mm:ss")},
            alt="Every time a bin became full")

    with ui.panel("log", "Message log"):
        rows = log.sort_values("time", ascending=False)
        rows = pd.DataFrame({
            "Time": rows["time"], "Event": rows["kind"].map(KINDS).fillna(rows["kind"]),
            "Bin": rows["bin"].str.title(), "Fullness": rows["percent"],
            "Telegram": rows["telegram"], "Worker": rows["by"].replace("", "—").fillna("—"),
            "Source": rows["source"].replace("", "Telegram bot")})
        with st.container(horizontal=True, vertical_alignment="bottom"):
            event = st.selectbox("Event", ["All events", *KINDS.values()], key="log_event", width=180)
            where = st.selectbox("Bin", ["All bins", *sorted(rows["Bin"].unique())], key="log_bin",
                                 width=150)
            st.download_button("Download (CSV)", rows.to_csv(index=False).encode(),
                               file_name="3rhythm_alerts.csv", mime="text/csv",
                               icon=":material/download:")
        if event != "All events":
            rows = rows[rows["Event"] == event]
        if where != "All bins":
            rows = rows[rows["Bin"] == where]
        if rows.empty:
            st.caption("No messages match.")
        else:
            st.dataframe(rows, hide_index=True, column_config={
                "Time": st.column_config.DatetimeColumn(format="D MMM YYYY, HH:mm:ss"),
                "Fullness": st.column_config.NumberColumn(format="%d%%")}, alt="Telegram message log")


def explain_new():
    src = theme.data_source()
    if src and not src.get("telegram") and theme.from_simulator():
        return ("Alerts are decided by the simulator. Its Telegram bot is off, so messages are "
                "recorded as “Not sent: Telegram off”, never as sent.")
    return ("Alerts are decided by the program that receives the bin readings (laptop host or "
            "simulator), so they happen whether or not this page is open. “Sent” means "
            "Telegram accepted the message.")


def actions_allowed():
    src = theme.data_source()
    if not src:
        return True, ""
    if src.get("admin_actions"):
        return True, ""
    if not theme.from_simulator():
        return False, ("This website only shows the hardware's alerts. Manage them on the laptop "
                       "dashboard, or press “I'm on it” in Telegram.")
    return False, ("Alert actions on the website need the same ECHOBIN_ADMIN_API_KEY in the "
                   "app's secrets and on the simulator. Workers can still press “I'm on it” "
                   "in Telegram.")


def act(alert_id, action):
    """Button callback: do the action, and keep the answer for the next run to show."""
    ok, message = data.alert_action(alert_id, action, ui.admin_name())
    st.session_state["alert_result"] = (ok, message or "Done.")
    if ok:
        st.session_state.pop("synced", None)


def show_result():
    result = st.session_state.pop("alert_result", None)
    if result:
        ok, message = result
        (st.success if ok else st.error)(message, icon=":material/check:" if ok
                                         else ":material/error:")


def open_alerts(table):
    live = table[table["status"] != "resolved"]
    if live.empty:
        st.caption("Nothing is waiting. Every full bin has been emptied.")
        return
    allowed, why = actions_allowed()
    st.text_input("Your name (recorded with your actions)", key="admin_name", max_chars=60,
                  placeholder="Administrator", width=320)
    now = pd.Timestamp.now()
    for r in live.itertuples():
        with st.container(key=f"alert_{r.id}", border=True):
            who = (f"{r.worker} is emptying it" if r.status == "in_progress" else
                   f"Acknowledged by {r.acknowledged_by}" if r.status == "acknowledged" else
                   "Nobody has responded yet")
            if r.reminders:
                who += f", {r.reminders} reminder{'s' if r.reminders > 1 else ''}"
            ui.rows([(f"{ui.dot(STATE_DOT[r.status])}{ui.esc(r.bin.title())} bin, alert #{r.id}",
                      f"<b>{r.last_percent}%</b>",
                      f"<span>{ui.esc(STATUS_LABELS[r.status])} · {r.severity} · "
                      f"full since {ui.human_age((now - r.opened_ts).total_seconds())}</span>"
                      f"<span>{ui.esc(who)}</span>")])
            with st.container(horizontal=True, gap="small"):
                st.button("Acknowledge", key=f"ack_{r.id}", icon=":material/visibility:",
                          disabled=not allowed or r.status != "new",
                          on_click=act, args=(r.id, "acknowledge"))
                st.button("Emptying in progress", key=f"start_{r.id}",
                          icon=":material/cleaning_services:",
                          disabled=not allowed or r.status == "in_progress",
                          on_click=act, args=(r.id, "start"))
                st.button("Mark emptied", key=f"resolve_{r.id}", icon=":material/task_alt:",
                          disabled=not allowed, on_click=act, args=(r.id, "resolve"))
    if why:
        st.caption(why)
    st.caption("Marking a bin emptied by hand closes the alert; the bin can alert again once its "
               "sensor reads the emptied level.")


def minutes_between(a, b):
    return ((b - a).dt.total_seconds() / 60).round(1)


def body():
    table = data.get("alerts")
    if table.empty:
        if not data.alerts().empty:            # only the old CSV log exists
            legacy()
            return
        st.caption(explain_new())
        st.info("Push a bin slider in the 3Rhythm Simulator above 80%." if theme.from_simulator()
                else "Alerts appear when a bin reading from echobin_host.py live reaches "
                     f"{ui.FULL_PERCENT}%.", title="No alerts yet",
                icon=":material/notifications:")
        return
    st.caption(explain_new())
    with ui.panel("waiting", "Open alerts"):
        show_result()
        open_alerts(table)

    sent = data.get("notifications")
    by_status = sent["status"].value_counts()
    ui.kpis([
        ("Full alerts", len(table), f"{int((table['status'] != 'resolved').sum())} still open"),
        ("Emptying in progress", int((table["status"] == "in_progress").sum()),
         f"{int(table['acknowledged_ts'].notna().sum())} acknowledged in total"),
        ("Resolved", int((table["status"] == "resolved").sum()),
         f"{int((table['resolved_by'] == 'sensor').sum())} confirmed by the sensor"),
        ("Delivered", int(by_status.get("sent", 0)),
         f"{int(by_status.get('failed', 0))} failed, "
         f"{int(by_status.get('not_configured', 0) + by_status.get('expired', 0))} not sent",
         "Sent means Telegram accepted the message. Not sent means no bot could deliver it."),
    ])

    with ui.panel("episodes", "Alert history"):
        st.dataframe(pd.DataFrame({
            "Alert": table["id"], "Bin": table["bin"].str.title(),
            "Status": table["status"].map(STATUS_LABELS), "Severity": table["severity"],
            "Opened": table["opened_ts"], "Peak": table["peak_percent"],
            "Worker": table["worker"].fillna("—"),
            "Response (min)": minutes_between(table["opened_ts"],
                                              table["started_ts"].fillna(table["acknowledged_ts"])),
            "Resolved after (min)": minutes_between(table["opened_ts"], table["resolved_ts"]),
            "Resolved by": table["resolved_by"].fillna("—"),
            "Reminders": table["reminders"]}), hide_index=True, column_config={
                "Opened": st.column_config.DatetimeColumn(format="D MMM YYYY, HH:mm:ss"),
                "Peak": st.column_config.NumberColumn(format="%d%%")},
            alt="Every full-bin alert with its status, response and resolution times")

    with ui.panel("log", "Message delivery log"):
        if sent.empty:
            st.caption("No messages yet.")
            return
        rows = pd.DataFrame({
            "Time": sent["ts"], "Alert": sent["alert_id"],
            "Message": sent["kind"].map(KINDS).fillna(sent["kind"]),
            "Bin": sent["bin"].str.title(), "Fullness": sent["percent"],
            "Delivery": sent["status"].map(DELIVERY).fillna(sent["status"]),
            "Attempts": sent["attempts"], "Problem": sent["error"].replace("", "—"),
            "Worker": sent["by_user"].replace("", "—")})
        with st.container(horizontal=True, vertical_alignment="bottom"):
            pick = st.selectbox("Delivery", ["All", *DELIVERY.values()], key="log_delivery",
                                width=220)
            st.download_button("Download (CSV)", rows.to_csv(index=False).encode(),
                               file_name="3rhythm_alert_messages.csv", mime="text/csv",
                               icon=":material/download:")
        if pick != "All":
            rows = rows[rows["Delivery"] == pick]
        st.dataframe(rows, hide_index=True, column_config={
            "Time": st.column_config.DatetimeColumn(format="D MMM YYYY, HH:mm:ss"),
            "Fullness": st.column_config.NumberColumn(format="%d%%")},
            alt="Every alert message and whether Telegram accepted it")


shell.show("Alerts", "Full-bin alerts, who is handling them, and what Telegram really delivered",
           body, period=False)
