"""Overview: the numbers, the five bins and what was sorted, on one screen."""
import streamlit as st

import auth
import data
import echobin_db as db
import shell
import theme
import ui
from charts import chart

auth.require_login(auth.DASHBOARD_PAGE)


def change(now, before):
    if now == before:
        return "Same as the period before"
    return f"{abs(now - before)} {'more' if now > before else 'fewer'} than the period before"


def numbers(period):
    s = data.get("summary", period.start)
    before = data.get("summary", period.before, period.start) if period.before else None
    some = s["total"] > 0
    ui.kpis([
        ("Items detected", s["total"],
         change(s["total"], before["total"]) if before and before["total"] else "In this period"),
        ("Classified", s["sorted"], f"{ui.pct(s['success_rate'])} of items" if some else "No items yet",
         "The model was confident enough to choose a material bin. This does not mean the choice "
         "was right."),
        ("Rejected", s["rejected"], f"{ui.pct(s['reject_rate'])} of items" if some else "No items yet",
         "The model was not confident enough, so the item went to the reject bin."),
        ("Verified accuracy", ui.pct(s["verified_rate"]) if s["reviewed"] else None,
         f"{s['reviewed']} items checked" if s["reviewed"] else "Check items in Review",
         "Of the items an administrator checked, the share that reached the right bin. "
         "Unchecked items never count."),
    ])


def latest(limit=5):
    found = data.get("detections_by_ids", data.get("recent_ids", limit))
    if found.empty:
        st.caption("Items appear here as soon as they are sorted.")
        return
    ui.rows([(f"{ui.swatch(r.sent_to_bin)}{ui.esc(r.predicted.title())}",
              f"{r.confidence * 100:.0f}% confident",
              "<span>" + ("Rejected, not sure enough" if r.sent_to_bin == "reject"
                          else f"{ui.esc(r.sent_to_bin.title())} bin")
              + f"</span><span>{ui.age(r.ts)}</span>") for r in found.itertuples()])


def body():
    period = data.period()
    levels = data.get("latest_levels")
    full = [f"{n.title()} ({levels[n]['percent']}%)" for n in db.BIN_ORDER
            if ui.bin_status(levels.get(n))[0] == "bad"]
    if full:
        st.error(f"**{'Bins' if len(full) > 1 else 'Bin'} to empty now:** {', '.join(full)}",
                 icon=":material/delete:")
    if not levels and not data.get("last_events")["detection"]:
        st.info("**No items yet.** Drop an item in the 3Rhythm Simulator and move its bin-level "
                "sliders. They appear here at the next update." if theme.from_simulator() else
                "**No items yet.** Drop an item on the real machine. It appears here at the next "
                "update." if theme.data_source() else
                "**No data yet.** Start echobin_host.py in live mode, or run dashboard/cloud_app.py "
                "to see data from the 3Rhythm Simulator.", icon=":material/inbox:")
    numbers(period)

    left, right = st.columns([1.75, 1], gap="small")
    with left, ui.panel("bins", "Bin levels", height="stretch"):
        ui.bin_levels(levels)
    with right, ui.panel("latest", "Latest items", height="stretch"):
        latest()

    left, right = st.columns([1.75, 1], gap="small")
    with left, ui.panel("activity", "Items over time", height="stretch"):
        tl = data.get("timeline", period.start, period.bucket)
        if tl.empty:
            st.caption("No items in this period.")
        else:
            chart(tl.rename(columns={"Sorted": "Classified"}), key="activity", height=290,
                  colors=[theme.colors()["fill"], theme.bin_colors()["reject"]],
                  alt="Items over time, split into classified and rejected")
    with right, ui.panel("materials", "Material distribution", height="stretch"):
        ui.share_bar(data.get("counts_by_bin", period.start))


shell.show("Overview", "What the machine has sorted, and which bins need attention", body)
