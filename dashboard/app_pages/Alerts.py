"""
Alerts page: what the Telegram bot told the workers, and how fast they reacted.
Shown in the sidebar next to the Dashboard page (see router.py). It reads
telegram_alerts.csv from ECHOBIN_DATA_DIR (default: the folder you started Streamlit in).
"""
import os
from pathlib import Path

import pandas as pd
import streamlit as st

import alert_stats
import auth
import theme
import ui
from charts import echo_chart

auth.require_login(auth.ALERTS_PAGE)

DATA_DIR = Path(os.environ.get("ECHOBIN_DATA_DIR", "."))
ALERTS_CSV = DATA_DIR / "telegram_alerts.csv"

if theme.page_header("Bin alerts", "Full-bin alerts for the workers, and how fast each bin was "
                     "emptied"):
    auth.sign_out()
theme.source_notice()
src = theme.data_source()
if src:
    if src.get("telegram"):
        st.caption("The simulator runs the Telegram bot: FULL, REMINDER and EMPTIED messages "
                   "below were really sent (see the Telegram column).")
    else:
        st.caption("Simulator alerts: FULL when a bin slider passes 80%, EMPTIED when it goes "
                   "back to 75% or lower. Telegram is off in the simulator, so no message was "
                   "sent and nobody can press 'I'm on it'.")
else:
    st.caption("Messages the Telegram bot sent to the workers' group, and how quickly each "
               "full bin was handled.")
if st.button("Refresh alerts", key="refresh_alerts", icon=":material/refresh:"):
    st.rerun()

df = alert_stats.load(ALERTS_CSV)
if df.empty:
    if src:
        st.info("**No alerts yet.** Push a bin slider in the 3Rhythm Simulator above 80%, "
                "then press Refresh alerts.", icon=":material/notifications:")
    else:
        st.info("No alerts yet. They appear here once `echobin_host.py live` (or "
                "`telegram_demo.py`) has sent its first message.")
    st.stop()

s = alert_stats.summary(df)
ui.kpis([
    ("Full alerts", s["full"], "A bin reached 80%"),
    ("Reminders", s["reminders"], "Sent while a bin stayed full"),
    ("Worker responses", s["responses"], "Pressed “I'm on it”"),
    ("Bins emptied", s["emptied"], "Back below the limit"),
    ("Failed sends", s["failed"], "Not accepted by Telegram"),
])
if s["not_sent"]:
    st.caption(f"{s['not_sent']} of these alerts are simulator alerts: no Telegram message "
               "was sent for them, so they count neither as sent nor as failed.")

ep = alert_stats.episodes(df)
waiting = ep[ep["emptied_at"].isna()]
with st.container(key="card_waiting"):
    st.subheader("Waiting to be emptied")
    if waiting.empty:
        st.caption("Nothing is waiting. Every full bin has been emptied.")
    else:
        now = pd.Timestamp.now()
        items = []
        for r in waiting.itertuples():
            who = f"{r.worker} is on it" if r.worker else "Nobody has responded yet"
            if r.reminders:
                who += f", {r.reminders} reminder{'s' if r.reminders > 1 else ''} sent"
            items.append(f'<div class="eb-row"><span class="name">{ui.dot("warn" if r.worker else "bad")}'
                         f'{ui.esc(r.bin.title())} bin</span><span class="val">Became full '
                         f'{ui.human_age((now - r.full_at).total_seconds())}</span>'
                         f'<small class="wide">{ui.esc(who)}</small></div>')
        ui.rows(items)

left, right = st.columns(2, gap="small")
done = ep.dropna(subset=["minutes_to_empty"])
replied = ep.dropna(subset=["minutes_to_respond"])
with left, st.container(key="card_empty", height="stretch"):
    st.subheader("Average minutes until emptied")
    if done.empty:
        st.caption("Shown once at least one full bin has been emptied.")
    else:
        per_bin = done.groupby("bin")["minutes_to_empty"].mean().round(1)
        echo_chart(per_bin.rename("Minutes to empty"), key="minutes-to-empty", height=240)
with right, st.container(key="card_respond", height="stretch"):
    st.subheader("Average minutes until “I'm on it”")
    if replied.empty:
        st.caption("Nobody has pressed the button yet.")
    else:
        per_bin = replied.groupby("bin")["minutes_to_respond"].mean().round(1)
        echo_chart(per_bin.rename("Minutes to respond"), key="minutes-to-respond", height=240)

with st.container(key="card_episodes"):
    st.subheader("Every time a bin became full")
    table = ep.rename(columns={
        "bin": "Bin", "full_at": "Full at", "responded_at": "Responded at",
        "emptied_at": "Emptied at", "worker": "Worker", "reminders": "Reminders",
        "minutes_to_respond": "Min to respond", "minutes_to_empty": "Min to empty"})
    table[["Min to respond", "Min to empty"]] = table[["Min to respond", "Min to empty"]].round(1)
    st.dataframe(table, hide_index=True, width="stretch")

with st.container(key="card_log"):
    st.subheader("Message log")
    log = df.sort_values("time", ascending=False)[
        ["time", "kind", "bin", "percent", "telegram", "by", "source"]].rename(columns={
        "time": "Time", "kind": "Type", "bin": "Bin", "percent": "Fullness (%)",
        "telegram": "Telegram", "by": "Worker", "source": "Source"})
    log["Source"] = log["Source"].replace("", "Telegram bot")
    st.dataframe(log, hide_index=True, width="stretch")
    st.download_button("Alert log (CSV)", log.to_csv(index=False).encode(),
                       file_name="3rhythm_alerts.csv", mime="text/csv",
                       icon=":material/download:")
