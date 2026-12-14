"""
Alerts page: what the Telegram bot told the workers, and how fast they reacted.
Streamlit shows this file in the sidebar next to the main dashboard. It reads
telegram_alerts.csv from ECHOBIN_DATA_DIR (default: the folder you started Streamlit in).
"""
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import alert_stats  # noqa: E402
import auth  # noqa: E402
import theme  # noqa: E402
from charts import echo_chart  # noqa: E402

DATA_DIR = Path(os.environ.get("ECHOBIN_DATA_DIR", "."))
ALERTS_CSV = DATA_DIR / "telegram_alerts.csv"

st.set_page_config(page_title="3Rhythm Alerts", page_icon="🔔", layout="wide")
theme.apply()                      # same light / dark mode as the Dashboard page
theme.top_bar()

TITLE = "Bin alerts"
SUBTITLE = "Full-bin alerts for the workers, and how fast each bin was emptied"
auth.require_login(TITLE, SUBTITLE)

theme.hero(TITLE, SUBTITLE, theme.status_pills())
theme.source_note()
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
if st.button("↻ Refresh alerts", key="refresh_alerts"):
    st.rerun()

df = alert_stats.load(ALERTS_CSV)
if df.empty:
    if src:
        st.info("**No alerts yet.** Push a bin slider in the 3Rhythm Simulator above 80%, "
                "then press Refresh alerts.", icon="🔔")
    else:
        st.info("No alerts yet. They appear here once `echobin_host.py live` (or "
                "`telegram_demo.py`) has sent its first message.")
    st.stop()

s = alert_stats.summary(df)
kpis = st.container(key="kpis")
c1, c2, c3, c4, c5 = kpis.columns(5)
c1.metric("Full alerts", s["full"])
c2.metric("Reminders", s["reminders"])
c3.metric("Worker responses", s["responses"], help="Times a worker pressed 'I'm on it'.")
c4.metric("Bins emptied", s["emptied"])
c5.metric("Failed sends", s["failed"], help="Messages Telegram did not accept "
          "(no internet, wrong token or the bot was removed from the group).")
if s["not_sent"]:
    st.caption(f"{s['not_sent']} of these alerts are simulator alerts: no Telegram message "
               "was sent for them, so they count neither as sent nor as failed.")

ep = alert_stats.episodes(df)
waiting = ep[ep["emptied_at"].isna()]
st.subheader("Waiting to be emptied")
if waiting.empty:
    st.success("Nothing is waiting. Every full bin has been emptied.")
else:
    now = pd.Timestamp.now()
    for _, r in waiting.iterrows():
        mins = int((now - r["full_at"]).total_seconds() // 60)
        who = f" · {r['worker']} is on it" if r["worker"] else " · nobody has responded"
        st.error(f"{r['bin'].title()} bin full for {mins} min{who}")

st.subheader("How fast workers react")
done = ep.dropna(subset=["minutes_to_empty"])
if done.empty:
    st.caption("Shown once at least one full bin has been emptied.")
else:
    left, right = st.columns(2)
    with left:
        st.caption("Average minutes from 'full' to 'emptied', per bin")
        per_bin = done.groupby("bin")["minutes_to_empty"].mean().round(1)
        echo_chart(per_bin.rename("Minutes to empty"), key="minutes-to-empty", height=260)
    with right:
        replied = ep.dropna(subset=["minutes_to_respond"])
        st.caption("Average minutes from 'full' to 'I'm on it', per bin")
        if replied.empty:
            st.caption("Nobody has pressed the button yet.")
        else:
            per_bin = replied.groupby("bin")["minutes_to_respond"].mean().round(1)
            echo_chart(per_bin.rename("Minutes to respond"), key="minutes-to-respond", height=260,
                       colors=[theme.colors()["accent2"]])

st.subheader("Every time a bin became full")
table = ep.rename(columns={
    "bin": "Bin", "full_at": "Full at", "responded_at": "Responded at",
    "emptied_at": "Emptied at", "worker": "Worker", "reminders": "Reminders",
    "minutes_to_respond": "Min to respond", "minutes_to_empty": "Min to empty"})
table[["Min to respond", "Min to empty"]] = table[["Min to respond", "Min to empty"]].round(1)
st.dataframe(table, hide_index=True, use_container_width=True)

st.subheader("Message log")
log = df.sort_values("time", ascending=False)[
    ["time", "kind", "bin", "percent", "telegram", "by", "source"]].rename(columns={
    "time": "Time", "kind": "Type", "bin": "Bin", "percent": "Fullness (%)",
    "telegram": "Telegram", "by": "Worker", "source": "Source"})
log["Source"] = log["Source"].replace("", "Telegram bot")
st.dataframe(log, hide_index=True, use_container_width=True)
st.download_button("Download alert log (CSV)", log.to_csv(index=False).encode(),
                   file_name="3rhythm_alerts.csv", mime="text/csv")
