"""Overview tab: sorting performance and material distribution."""
import streamlit as st

import echobin_db as db
import theme
import ui
from charts import echo_chart


def change(now, before):
    """'12 more than the period before'."""
    if now == before:
        return "Same as the period before"
    return f"{abs(now - before)} {'more' if now > before else 'fewer'} than the period before"


def latest_items(conn, limit=6):
    found = db.detections_by_ids(conn, db.recent_ids(conn, limit))
    if found.empty:
        st.caption("No items yet.")
        return
    items = []
    for r in found.itertuples():
        where = f"{r.sent_to_bin.title()} bin" if r.sent_to_bin != "reject" else "Reject bin, unsure"
        items.append(f'<div class="eb-row"><span class="name">{ui.swatch(r.sent_to_bin)}'
                     f'{ui.esc(r.predicted.title())}</span>'
                     f'<span class="val">{r.confidence * 100:.0f}%</span>'
                     f'<small>{ui.esc(where)}</small><small class="val">{ui.age(r.ts)}</small></div>')
    ui.rows(items)


def distribution(counts):
    total = int(counts.sum())
    if not total:
        st.caption("No items in this period.")
        return
    bc = theme.bin_colors()
    ui.rows([f'<div class="eb-row"><span class="name">{ui.swatch(name)}'
             f'{"Rejected" if name == "reject" else ui.esc(name.title())}</span>'
             f'<span class="val"><b>{n}</b> <small>{n / total * 100:.0f}%</small></span>'
             f'{ui.meter(n / total * 100, bc.get(name, theme.colors()["accent"]))}</div>'
             for name, n in counts.items()])


def show(conn, period):
    s = db.summary(conn, period.start)
    before = db.summary(conn, period.before, period.start) if period.before else None
    ui.kpis([
        ("Items detected", s["total"],
         change(s["total"], before["total"]) if before and before["total"] else period.name),
        ("Sorted into a material bin", s["sorted"],
         f"{ui.pct(s['success_rate'])} of all items" if s["total"] else period.name),
        ("Rejected, low confidence", s["rejected"],
         f"{ui.pct(s['reject_rate'])} of all items" if s["total"] else period.name),
        ("Verified accuracy", ui.pct(s["verified_rate"]) if s["reviewed"] else None,
         f"Reached the right bin, {s['reviewed']} checked" if s["reviewed"]
         else "Check some items in the Review tab"),
    ])
    st.caption("“Sorted” means the model was confident enough to choose a bin. It does not mean "
               "the choice was right: only items checked by an admin count towards accuracy."
               + (f" For those, the model's first guess was right {ui.pct(s['guess_rate'])} of "
                  "the time, before the reject rule." if s["reviewed"] else ""))

    left, right = st.columns([1.7, 1], gap="small")
    with left, st.container(key="card_activity", height="stretch"):
        st.subheader("Sorting activity")
        tl = db.timeline(conn, period.start, period.bucket)
        if tl.empty:
            st.caption("No items in this period.")
        else:
            echo_chart(tl, key="activity", stacked=True, height=400,
                       colors=[theme.colors()["accent"], theme.colors()["idle"]])
    with right, st.container(key="card_latest", height="stretch"):
        st.subheader("Latest items")
        latest_items(conn)

    left, right = st.columns([1, 1.7], gap="small")
    with left, st.container(key="card_materials", height="stretch"):
        st.subheader("Material distribution")
        distribution(db.counts_by_bin(conn, period.start))
    with right, st.container(key="card_confidence", height="stretch"):
        st.subheader("Model confidence")
        hist = db.confidence_histogram(conn, period.start)
        if hist.sum() == 0:
            st.caption("No items in this period.")
        else:
            echo_chart(hist.rename("Items"), key="confidence", height=250)
            st.caption("Items below the threshold (default 40%) are rejected. Many rejects just "
                       "under it suggest the threshold is too strict; many wrong sorts at high "
                       "confidence suggest the model needs more data.")
