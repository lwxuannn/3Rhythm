"""
EchoBin admin dashboard.

Run from the repo root (the folder that holds detections.csv and bin_levels.csv):

    set ECHOBIN_ADMIN_PASSWORD=choose-a-password          (Windows)
    export ECHOBIN_ADMIN_PASSWORD=choose-a-password       (Mac / Linux)
    streamlit run dashboard/app.py

Optional: ECHOBIN_DATA_DIR=<folder> to read the CSVs and keep echobin.db elsewhere.
To show the sorting SIMULATION instead, run dashboard/cloud_app.py (see README).
"""
import hmac
import html
import os
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

import echobin_db as db
import theme
from charts import bins_chart, echo_chart

DATA_DIR = Path(os.environ.get("ECHOBIN_DATA_DIR", "."))
DETECTIONS_CSV = DATA_DIR / "detections.csv"
LEVELS_CSV = DATA_DIR / "bin_levels.csv"
DB_PATH = DATA_DIR / "echobin.db"

FULL_PERCENT = 80      # same as FULL_ALERT_PERCENT in the firmware
WARN_PERCENT = 60
STALE_SECONDS = 180    # readings are stored once a minute, so allow a few missed ones

# label -> (hours back or None for all time, chart bucket size)
PERIODS = {
    "Last hour": (1, "5min"),
    "Last 24 hours": (24, "60min"),
    "Last 7 days": (168, "360min"),
    "Last 30 days": (720, "1D"),
    "All time": (None, "1D"),
}

DASHBOARD_TITLE = "EchoBin Admin Dashboard"
st.set_page_config(page_title=DASHBOARD_TITLE, page_icon="♻️", layout="wide")
theme.apply()
C = theme.colors()
dark_mode = theme.is_dark()


# -------------------------------------------------------------------- login
def require_login():
    password = os.environ.get("ECHOBIN_ADMIN_PASSWORD")
    if not password:
        theme.hero(DASHBOARD_TITLE, "Smart waste sorting · admin view")
        st.error("No admin password is set, so the dashboard is locked.")
        st.code("set ECHOBIN_ADMIN_PASSWORD=choose-a-password      (Windows)\n"
                "export ECHOBIN_ADMIN_PASSWORD=choose-a-password   (Mac / Linux)")
        st.caption("Set it in the same terminal, then run the dashboard again.")
        st.stop()
    if st.session_state.get("signed_in"):
        return
    theme.hero(DASHBOARD_TITLE, "Smart waste sorting · admin view", theme.source_pills())
    with st.sidebar:
        theme.theme_toggle()
    _, middle, _ = st.columns([1, 1.3, 1])
    with middle:
        with st.form("login"):
            st.markdown("### 🔐 Admin sign-in")
            entered = st.text_input("Admin password", type="password",
                                    placeholder="Enter the admin password")
            go = st.form_submit_button("Sign in", use_container_width=True)
        st.markdown('<div class="eb-login-note">For the EchoBin team only.</div>',
                    unsafe_allow_html=True)
        if go:
            if hmac.compare_digest(entered.encode(), password.encode()):
                st.session_state["signed_in"] = True
                st.rerun()
            time.sleep(1)                       # slow down password guessing
            st.error("Wrong password.")
    st.stop()


# ------------------------------------------------------------------ helpers
def pct(x):
    return "—" if x is None else f"{x * 100:.1f}%"


def clean(value):
    return None if pd.isna(value) or value == "" else value


def seconds_ago(ts):
    return (datetime.now() - datetime.strptime(ts, db.TS_FORMAT)).total_seconds()


def human_age(seconds):
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f"{seconds}s ago"
    if seconds < 5400:
        return f"{seconds // 60} min ago"
    if seconds < 172800:
        return f"{seconds // 3600} h ago"
    return f"{seconds // 86400} days ago"


def bin_status(info):
    """(icon, label, status colour, percent or None) for one bin's latest reading."""
    if info is None:
        return "⚪", "No data yet", theme.STATUS["idle"], None
    age = seconds_ago(info["ts"])
    p = info["percent"]
    if age > STALE_SECONDS:
        return "⚪", f"Sensor silent · {human_age(age)}", theme.STATUS["idle"], p
    if p >= FULL_PERCENT:
        return "🔴", "Full: empty it", theme.STATUS["critical"], p
    if p >= WARN_PERCENT:
        return "🟡", "Filling up", theme.STATUS["warning"], p
    return "🟢", "OK", theme.STATUS["good"], p


def bin_cards(levels_now):
    bc = theme.bin_colors()
    cards = []
    for name in db.BIN_ORDER:
        info = levels_now.get(name)
        icon, label, _, percent = bin_status(info)
        fill = 0 if percent is None else max(0, min(100, int(percent)))
        sub = (f"{info['distance_mm']} mm to contents · {human_age(seconds_ago(info['ts']))}"
               if info else "Waiting for the first reading")
        cards.append(
            f'<div class="eb-bin"><div class="eb-bin-head">'
            f'<span class="eb-bin-name"><span class="eb-swatch" style="background:{bc[name]}"></span>'
            f'{name.title()}</span>'
            f'<span class="eb-bin-pct">{"—" if percent is None else f"{percent}%"}</span></div>'
            f'<div class="eb-tank" role="img" aria-label="{name} bin {fill}% full">'
            f'<div class="eb-tank-fill" style="height:{fill}%;background:linear-gradient(180deg,'
            f'{bc[name]}cc,{bc[name]})"></div>'
            f'<div class="eb-tank-line" style="bottom:{FULL_PERCENT}%"><span>{FULL_PERCENT}%</span></div>'
            f'</div><div class="eb-chip">{icon} {html.escape(label)}</div>'
            f'<div class="eb-sub">{html.escape(sub)}</div></div>')
    st.markdown(f'<div class="eb-bins">{"".join(cards)}</div>', unsafe_allow_html=True)


def recent_feed(conn, limit=6):
    rows = conn.execute("SELECT ts, predicted, confidence, sent_to_bin FROM detections "
                        "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    if not rows:
        st.caption("No drops yet. Drop an item in the simulation and it appears here.")
        return
    bc = theme.bin_colors()
    items = []
    for ts, predicted, conf, sent in rows:
        color = bc.get(sent, C["accent"])
        arrow = f"→ {sent.title()} bin" if sent != "reject" else "→ Reject bin (unsure)"
        items.append(
            f'<div class="eb-drop"><div><b>{html.escape(predicted.title())}</b> '
            f'<small>{html.escape(arrow)}</small></div>'
            f'<small>{conf * 100:.0f}% · {human_age(seconds_ago(ts))}</small>'
            f'<div class="eb-bar"><i style="width:{conf * 100:.0f}%;background:{color}"></i></div>'
            f'</div>')
    st.markdown(f'<div class="eb-feed">{"".join(items)}</div>', unsafe_allow_html=True)


# --------------------------------------------------------------------- page
require_login()

conn = db.connect(DB_PATH)
new_det, new_lvl = db.sync(conn, DETECTIONS_CSV, LEVELS_CSV)
source = theme.data_source()

with st.sidebar:
    st.markdown("## ♻️ EchoBin")
    theme.theme_toggle()
    st.divider()
    period_name = st.selectbox("Period", list(PERIODS), index=1, key="dashboard_period")
    hours, bucket = PERIODS[period_name]
    start = db.since(hours)
    simulated = bool(source) and source["kind"] == "simulation"
    live = st.toggle("Live mode (auto-refresh)", value=simulated, key="live_mode")
    every = st.slider("Refresh every (seconds)", 3, 60, 5 if simulated else 10)
    st.divider()
    if source:
        st.caption(source["sidebar"])
    else:
        st.caption(f"Data folder: {DATA_DIR.resolve()}")
        st.caption(f"Imported this refresh: {new_det} drops, {new_lvl} level readings")
    if st.button("Sign out", use_container_width=True):
        st.session_state["signed_in"] = False
        st.rerun()

pills = theme.source_pills() + [(f"Updated {datetime.now():%H:%M:%S}", "")]
theme.hero(DASHBOARD_TITLE, "Smart waste sorting · sound-based AI · admin view", pills)
theme.source_banner()

levels_now = db.latest_levels(conn)
for name in db.BIN_ORDER:
    info = levels_now.get(name)
    if info and info["percent"] >= FULL_PERCENT and seconds_ago(info["ts"]) <= STALE_SECONDS:
        st.error(f"**{name.title()} bin is {info['percent']}% full.** Please empty it.", icon="🚨")

total_ever = conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0]
if total_ever == 0 and not levels_now:
    if source:
        st.info("No simulated drops yet. Open the simulation, drop an item and move the "
                "bin-level sliders. This page updates by itself in Live mode.")
    else:
        st.info("No data yet. Start echobin_host.py in live mode (it writes detections.csv and "
                "bin_levels.csv), or try the fake data: "
                "`python dashboard/make_demo_data.py --out demo_data`, then run the dashboard "
                "with `ECHOBIN_DATA_DIR=demo_data`.")

tab_overview, tab_bins, tab_review = st.tabs(["📊 Overview", "🗑️ Bin fullness",
                                              "✅ Review & report"])

# ---------------------------------------------------------------- overview
with tab_overview:
    s = db.summary(conn, start)
    with st.container(key="kpis"):
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Total drops", s["total"], help=f"Items dropped in: {period_name.lower()}.")
        c2.metric("Success rate", pct(s["success_rate"]),
                  help="Share of drops sorted into a material bin (glass, metal, paper or "
                       "plastic) instead of reject. This is NOT accuracy: the system cannot "
                       "know if the sorted item was really that material. See Verified accuracy.")
        c3.metric("Reject rate", pct(s["reject_rate"]),
                  help="Share of drops the model was not sure about (confidence below the "
                       "host's CONF_MIN, default 40%). They go to the reject bin for manual "
                       "checking.")
        c4.metric("Verified accuracy", pct(s["verified_rate"]),
                  help=f"Among the {s['reviewed']} drops you reviewed in this period, the share "
                       "that ended up in the correct bin. Review drops in the third tab.")
    if s["reviewed"] == 0 and s["total"] > 0:
        st.caption("Verified accuracy needs your input: open 'Review & report' and tell the "
                   "dashboard what a few items really were.")
    elif s["reviewed"]:
        st.caption(f"Based on {s['reviewed']} reviewed drops. The model's top guess was right "
                   f"{pct(s['guess_rate'])} of the time (before the reject rule).")

    st.write("")
    left, right = st.columns([1.6, 1])
    with left, st.container(key="card_drops"):
        st.subheader("Drops over time")
        tl = db.timeline(conn, start, bucket)
        if tl.empty:
            st.caption("No drops in this period.")
        else:
            bc = theme.bin_colors()
            echo_chart(tl, key="drops-over-time", stacked=True,
                       colors=[theme.series_colors()[0], bc["reject"]])
    with right, st.container(key="card_feed"):
        st.subheader("Latest drops")
        recent_feed(conn)

    left, right = st.columns(2)
    with left, st.container(key="card_bins"):
        st.subheader("Where the items went")
        counts = db.counts_by_bin(conn, start)
        if counts.sum() == 0:
            st.caption("No drops in this period.")
        else:
            bins_chart(counts, key="items-by-bin")
    with right, st.container(key="card_success"):
        st.subheader("Success rate over time")
        if tl.empty:
            st.caption("No drops in this period.")
        else:
            rate = (tl["Sorted"] / (tl["Sorted"] + tl["Rejected"]) * 100).rename("Success rate (%)")
            echo_chart(rate, key="success-rate", kind="line", percent=True, area=True,
                       colors=[theme.STATUS["good"]])

    with st.container(key="card_confidence"):
        st.subheader("Model confidence")
        hist = db.confidence_histogram(conn, start)
        if hist.sum() == 0:
            st.caption("No drops in this period.")
        else:
            echo_chart(hist.rename("Drops"), key="model-confidence", height=240,
                       colors=[C["accent"]])
            st.caption("Drops under the CONF_MIN threshold (default 40%) become rejects. "
                       "Lots of rejects just above that line suggest the threshold is too strict; "
                       "lots of wrong sorts at high confidence suggest the model needs more data.")

# -------------------------------------------------------------------- bins
with tab_bins:
    st.subheader("Current fullness")
    bin_cards(levels_now)
    st.caption("Left to right as built. The dashed line is the 80% alert level. A bin only "
               "shows a value once its distance sensor has been calibrated (CAL EMPTY and "
               "CAL FULL), or once its slider moves in the simulation.")

    st.write("")
    left, right = st.columns([1.6, 1])
    with left, st.container(key="card_history"):
        st.subheader("Fullness history")
        hist_levels = db.level_history(conn, start, bucket)
        if hist_levels.empty:
            st.caption("No level readings in this period.")
        else:
            bc = theme.bin_colors()
            echo_chart(hist_levels, key="fullness-history", kind="line", percent=True,
                       colors=[bc.get(col, C["accent"]) for col in hist_levels.columns])
            st.caption("A drop back to near 0% means somebody emptied that bin.")
    with right, st.container(key="card_alerts"):
        st.subheader("Full-bin alerts")
        alerts = db.full_alerts(conn, 20)
        if alerts.empty:
            st.caption("No bin has reached 80% yet.")
        else:
            alerts["bin"] = alerts["bin"].str.title()
            alerts = alerts.rename(columns={"ts": "Time", "bin": "Bin", "percent": "Fullness (%)"})
            st.dataframe(alerts, hide_index=True, use_container_width=True)

# ------------------------------------------------------------------ review
with tab_review:
    st.subheader("Check recent drops")
    st.write("The system cannot see what an item really was. Open the reject bin and the "
             "material bins now and then, and tell the dashboard the true material of a few "
             "recent drops. That gives the Verified accuracy number and the table below.")

    if "review_ids" not in st.session_state:
        st.session_state["review_ids"] = db.recent_ids(conn, 50)
        st.session_state["review_ver"] = 0

    if st.button("Load the newest 50 drops"):
        st.session_state["review_ids"] = db.recent_ids(conn, 50)
        st.session_state["review_ver"] += 1
        st.rerun()

    shown = db.detections_by_ids(conn, st.session_state["review_ids"])
    if shown.empty:
        st.caption("No drops to review yet.")
    else:
        table = pd.DataFrame({
            "id": shown["id"],
            "Time": shown["ts"],
            "Model guess": shown["predicted"],
            "Confidence (%)": (shown["confidence"] * 100).round().astype(int),
            "Sent to bin": shown["sent_to_bin"],
            "True material": shown["true_label"].astype(object).where(shown["true_label"].notna(), None),
        })
        with st.form("review_form"):
            edited = st.data_editor(
                table,
                hide_index=True,
                use_container_width=True,
                disabled=["id", "Time", "Model guess", "Confidence (%)", "Sent to bin"],
                column_config={
                    "True material": st.column_config.SelectboxColumn(
                        "True material", options=db.MATERIALS, required=False),
                    "Confidence (%)": st.column_config.ProgressColumn(
                        "Confidence (%)", format="%d%%", min_value=0, max_value=100),
                },
                key=f"review_editor_{st.session_state['review_ver']}",
            )
            save = st.form_submit_button("Save reviews")
        if save:
            changes = []
            for (_, before), (_, after) in zip(table.iterrows(), edited.iterrows()):
                if clean(before["True material"]) != clean(after["True material"]):
                    changes.append((int(before["id"]), clean(after["True material"])))
            if changes:
                db.save_reviews(conn, changes)
                st.session_state["review_ver"] += 1
                st.rerun()
            else:
                st.info("Nothing changed.")

    st.subheader("Reviewed drops: true material vs bin")
    cm = db.confusion(conn, start)
    if cm.values.sum() == 0:
        st.caption("No reviewed drops in this period yet.")
    else:
        st.dataframe(cm, use_container_width=True)
        st.caption("Correct sorts are on the diagonal (glass→glass, metal→metal, ...). "
                   "Anything in the 'reject' column was held back for manual checking.")

    st.subheader("Export")
    e1, e2 = st.columns(2)
    e1.download_button("Download drops (CSV)", db.detections(conn).to_csv(index=False).encode(),
                       file_name="echobin_drops.csv", mime="text/csv")
    e2.download_button("Download bin levels (CSV)", db.levels(conn).to_csv(index=False).encode(),
                       file_name="echobin_levels.csv", mime="text/csv")

if live:
    time.sleep(every)
    st.rerun()
