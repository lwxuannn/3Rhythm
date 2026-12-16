"""History: every detection with its id, and its audit trail from capture to storage.

A command being sent and the ESP32 confirming its servo sequence are shown as different steps;
nothing here claims an item physically reached its bin, because no sensor checks that."""
from functools import partial

import pandas as pd
import streamlit as st

import auth
import data
import echobin_db as db
import shell
import ui

auth.require_login(auth.HISTORY_PAGE)

REVIEW = {"All items": None, "Not reviewed": "unreviewed", "Low confidence": "flagged",
          "Reviewed": "reviewed", "Corrected": "corrected", "Ambiguous": "ambiguous"}


def trail(det_id):
    item = data.get("detection", det_id)
    if item is None:
        st.caption("That item is no longer in the database.")
        return
    review = (f"{item['review_status']}: {item['true_label']}" if item["true_label"]
              else item["review_status"] or "not reviewed")
    ui.rows([(f"{ui.swatch(item['predicted'])}{ui.esc(item['uid'] or 'Item ' + str(item['id']))}",
              f"{item['confidence'] * 100:.0f}% {ui.esc(item['predicted'])}",
              f"<span>Sent to the {ui.esc(item['sent_to_bin'])} bin · "
              f"{ui.esc(db.SORT_LABELS.get(item['sort_status'] or '', 'Sorting status not recorded'))}"
              f"</span><span>Review: {ui.esc(review)}</span>")])
    if item["probs"]:
        st.caption("Model scores: " + ", ".join(
            f"{k} {v * 100:.0f}%" for k, v in sorted(item["probs"].items(), key=lambda x: -x[1])))
    if not item["uid"]:
        st.caption("This item was recorded before detection ids existed, so it has no audit "
                   "trail.")
        return
    events = data.get("events_for", item["uid"])
    if events.empty:
        st.caption("No events recorded for this item.")
        return
    st.dataframe(pd.DataFrame({
        "Time": events["ts"], "Step": events["kind"].map(db.EVENT_LABELS).fillna(events["kind"]),
        "Detail": events["detail"], "Reported by": events["source"]}), hide_index=True,
        column_config={"Time": st.column_config.DatetimeColumn(format="D MMM, HH:mm:ss")},
        alt=f"Audit trail of detection {item['uid']}")


def _pick(key, ids):
    """Remember the chosen item by its id, not its row: with live updates new items are added
    at the top, and the audit trail must stay on the item the admin picked."""
    rows = st.session_state[key].selection.rows
    st.session_state["hist_pick"] = int(ids[rows[0]]) if rows and rows[0] < len(ids) else None


def _close():
    st.session_state["hist_pick"] = None
    st.session_state["hist_ver"] = st.session_state.get("hist_ver", 0) + 1   # clears the row


def body():
    period = data.period()
    with st.container(horizontal=True, vertical_alignment="bottom"):
        material = st.selectbox("Material", ["Any", *map(str.title, db.BIN_ORDER)],
                                key="hist_material", width=160)
        review = st.selectbox("Review", list(REVIEW), key="hist_review", width=180)
    found = data.get("history", period.start, None,
                     None if material == "Any" else material.lower(), REVIEW[review])
    with ui.panel("detections", "Detections"):
        if found.empty:
            st.caption("No items match in this period.")
            return
        table = pd.DataFrame({
            "Item": found["id"], "Detection id": found["uid"].fillna("—"), "Time": found["ts"],
            "Source": found["source"].fillna("—"), "Model guess": found["predicted"].str.title(),
            "Confidence": (found["confidence"] * 100).round().astype(int),
            "Sent to": found["sent_to_bin"].str.title(),
            "Sorting": found["sort_status"].map(db.SORT_LABELS).fillna("Not recorded"),
            "Review": found["review_status"].fillna("").str.title().replace("", "—"),
            "Really was": found["true_label"].fillna("—").str.title()})
        ids = [int(i) for i in found["id"]]
        # A new key whenever the rows above could move (new items, other filters), so a
        # highlighted row never points at a different item than the trail below.
        key = (f"hist_table_{material}_{review}_{period.name}_{ids[0]}_"
               f"{st.session_state.get('hist_ver', 0)}")
        pick = st.session_state.get("hist_pick")
        st.dataframe(
            table, hide_index=True, height=360, key=key, on_select=partial(_pick, key, ids),
            selection_default={"selection": {"rows": [ids.index(pick)]}} if pick in ids else None,
            selection_mode="single-row", column_config={
                "Time": st.column_config.DatetimeColumn(format="D MMM, HH:mm:ss"),
                "Confidence": st.column_config.ProgressColumn(format="%d%%", min_value=0,
                                                              max_value=100)},
            alt="Detections with their sorting and review status")
        st.caption(f"{len(found)} newest items shown. New items appear at the top by themselves. "
                   "Select a row to see its audit trail.")
    with ui.panel("trail", "Audit trail"):
        if pick is None:
            st.caption("Select an item above.")
            return
        with st.container(horizontal=True, vertical_alignment="center"):
            st.caption(f"Item {pick}. It stays here while new items arrive.")
            st.button("Close", key="hist_close", icon=":material/close:", on_click=_close)
        trail(pick)


# Live: new detections and their sorting / review status appear by themselves. The chosen
# item is kept by its id (see _pick), so the audit trail does not jump.
shell.show("History", "Every detection, and what happened to it step by step", body)
