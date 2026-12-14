"""Alerts: what the Telegram bot told the workers, and how fast they reacted. Reads
telegram_alerts.csv from ECHOBIN_DATA_DIR (default: the folder you started Streamlit in)."""
import pandas as pd
import streamlit as st

import alert_stats
import auth
import data
import shell
import theme
import ui

auth.require_login(auth.ALERTS_PAGE)

KINDS = {"FULL": "Bin full", "REMINDER": "Reminder", "ACK": "Worker response", "EMPTIED": "Emptied"}


def explain():
    src = theme.data_source()
    if not src:
        return "Messages the Telegram bot sent to the workers' group."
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


def body():
    log = data.alerts()
    st.caption(explain())
    if log.empty:
        st.info("**No alerts yet.** Push a bin slider in the 3Rhythm Simulator above 80%."
                if theme.data_source() else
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


shell.show("Alerts", "Full-bin alerts for the workers, and how fast each bin was emptied", body,
           period=False)
