"""Review: an administrator says what items really were. Nothing on this page moves by itself.

The model's original guess is never changed: the answer is stored next to it (true_label,
review_status), and every change is kept in review_log. Ambiguous items are left out of
every accuracy figure."""
import pandas as pd
import streamlit as st

import auth
import data
import echobin_db as db
import shell
import theme
import ui
from echobin_core.config import settings

auth.require_login(auth.REVIEW_PAGE)


def _clean(value):
    return None if pd.isna(value) or value == "" else value


def _reload():
    """Fetch the table again. It is otherwise kept still, so rows never move while somebody
    is editing."""
    st.session_state.pop("review_ids", None)
    st.session_state["review_ver"] = st.session_state.get("review_ver", 0) + 1


def _save(changes):
    conn = data.connect()
    try:
        n = db.save_reviews(conn, changes, by=ui.admin_name())
    finally:
        conn.close()
    _reload()
    st.toast(f"Saved {n} item{'s' if n != 1 else ''}", icon=":material/check:")


def next_item():
    skipped = st.session_state.setdefault("review_skipped", [])
    item = data.get("next_to_review", tuple(skipped))
    if item is None:
        st.caption("No more items to check, apart from the ones you skipped." if skipped
                   else "There are no items waiting to be checked.")
        if skipped and st.button("Show skipped items again", key="review_unskip"):
            st.session_state["review_skipped"] = []
            st.rerun()
        return
    flag = (f"<span>Low confidence: below the {settings.review_confidence:.0%} review level"
            "</span>" if item["needs_review"] else "")
    ui.rows([(f"{ui.swatch(item['predicted'])}The model heard {ui.esc(item['predicted'])}",
              f"{item['confidence'] * 100:.0f}% confident",
              f"<span>Item {item['id']}{' (' + ui.esc(item['uid']) + ')' if item['uid'] else ''}"
              f", sent to the {ui.esc(item['sent_to_bin'])} bin</span>"
              f"<span>{item['ts']}</span>{flag}")])
    if item["probs"]:
        st.caption("Model scores: " + ", ".join(
            f"{k} {v * 100:.0f}%" for k, v in sorted(item["probs"].items(), key=lambda x: -x[1]))
            + ". A score is the model's confidence, not proof that it is right.")
    st.markdown("**What was it really?**")
    with st.container(key="review_answers", horizontal=True, gap="small"):
        # the item id is part of each key, so a late click can never label a newer item
        for m in db.MATERIALS:
            if st.button(m.title(), key=f"answer_{m}_{item['id']}"):
                _save([(item["id"], m)])
                st.rerun()
        if st.button("Can't tell", key=f"answer_ambiguous_{item['id']}", type="secondary",
                     help="Ambiguous: kept out of every accuracy figure"):
            conn = data.connect()
            try:
                db.review_detection(conn, item["id"], "ambiguous", by=ui.admin_name())
            finally:
                conn.close()
            _reload()
            st.rerun()
        if st.button("Skip", key=f"answer_skip_{item['id']}", type="tertiary"):
            skipped.append(item["id"])
            st.rerun()


def accuracy(period):
    acc = db.accuracy_by_material(data.get("confusion", period.start))
    if acc.empty:
        st.caption("Accuracy appears here after you check some items from this period. The system "
                   "cannot know what an item really was.")
        return
    ui.rows([(f"{ui.swatch(r.material)}{r.material.title()}", f"<b>{r.rate * 100:.0f}%</b>",
              f"<span>{r.correct} of {r.reviewed} checked items reached the right bin</span>")
             for r in acc.itertuples()])


def table():
    with st.container(horizontal=True, vertical_alignment="bottom"):
        show = st.selectbox("Show", list(db.REVIEW_FILTERS), key="review_show", width=190,
                            on_change=_reload)
        guess = st.selectbox("Model guess", ["Any material", *map(str.title, db.MATERIALS)],
                             key="review_guess", width=170, on_change=_reload)
        st.button("Load newest", key="review_load", icon=":material/refresh:", on_click=_reload)
    if "review_ids" not in st.session_state:
        st.session_state["review_ids"] = data.get(
            "recent_ids", 50, show, None if guess == "Any material" else guess.lower())
    shown = data.get("detections_by_ids", st.session_state["review_ids"])
    if shown.empty:
        st.caption("No items match.")
        st.session_state.pop("review_ids", None)      # nothing to protect: look again next time
        return
    rows = pd.DataFrame({
        "id": shown["id"], "Time": pd.to_datetime(shown["ts"]), "Model guess": shown["predicted"].str.title(),
        "Confidence": (shown["confidence"] * 100).round().astype(int),
        "Sent to": shown["sent_to_bin"].str.title(),
        "Really was": shown["true_label"].astype(object).where(shown["true_label"].notna(), None),
        "Review": shown["review_status"].fillna("").str.title().replace("", "—")
        .where(~shown["needs_review"].astype(bool) | shown["review_status"].notna(),
               "Low confidence"),
    })
    with st.form("review_form", border=False):
        edited = st.data_editor(
            rows, hide_index=True, height=420, placeholder="Not checked",
            # the answer sits next to the guess, so both fit on a phone
            column_order=["id", "Model guess", "Really was", "Review", "Confidence", "Sent to",
                          "Time"],
            disabled=["id", "Time", "Model guess", "Confidence", "Sent to", "Review"],
            column_config={
                "id": st.column_config.NumberColumn("Item", width="small"),
                "Time": st.column_config.DatetimeColumn(format="D MMM YYYY, HH:mm:ss"),
                "Model guess": st.column_config.TextColumn(width="small"),
                "Confidence": st.column_config.ProgressColumn(
                    "Confidence", format="%d%%", min_value=0, max_value=100),
                "Really was": st.column_config.SelectboxColumn(
                    "Really was", options=db.MATERIALS, format_func=str.title, required=False),
            },
            key=f"review_editor_{st.session_state.get('review_ver', 0)}")
        with st.container(horizontal=True, vertical_alignment="center"):
            save = st.form_submit_button("Save corrections", type="primary")
            st.caption("Double-click a cell under “Really was” to set, change or clear it.")
    if save:
        changes = [(int(i), _clean(after)) for i, before, after in
                   zip(rows["id"], rows["Really was"], edited["Really was"])
                   if _clean(before) != _clean(after)]
        if changes:
            _save(changes)
            st.rerun()
        st.info("Nothing was changed, so nothing was saved.")


def body():
    if theme.data_source() and not theme.from_simulator():
        st.info("**Review on the laptop dashboard instead.** Answers given on this website are "
                "not sent to the hardware laptop and can be lost.", icon=":material/info:")
    left, right = st.columns([1.2, 1], gap="small")
    with left, ui.panel("next", "Check the next item", height="stretch"):
        next_item()
    with right, ui.panel("accuracy", "Verified accuracy by material", height="stretch"):
        accuracy(data.period())
    with ui.panel("table", "Review and correct"):
        table()
    with ui.panel("corrections", "Review history"):
        log = data.get("review_log")
        if log.empty:
            st.caption("No reviews yet. Every answer and every change is kept here.")
        else:
            st.dataframe(pd.DataFrame({
                "Time": log["ts"], "Item": log["detection_id"], "Model guess": log["predicted"],
                "Before": log["old_label"].fillna("—"), "After": log["new_label"].fillna("—"),
                "Answer": log["status"].str.title(), "By": log["by_user"].replace("", "—")}),
                hide_index=True, height=260, column_config={
                    "Time": st.column_config.DatetimeColumn(format="D MMM, HH:mm:ss")},
                alt="Every review answer and change, newest first")
    with ui.panel("export", "Export"):
        dataset = data.get("verified_dataset")
        with st.container(horizontal=True):
            st.download_button("Verified dataset (CSV)", dataset.to_csv(index=False).encode(),
                               file_name="3rhythm_verified_dataset.csv", mime="text/csv",
                               icon=":material/dataset:", disabled=dataset.empty)
            st.download_button("Items (CSV)", data.get("detections").to_csv(index=False).encode(),
                               file_name="3rhythm_drops.csv", mime="text/csv",
                               icon=":material/download:")
            st.download_button("Bin levels (CSV)", data.get("levels").to_csv(index=False).encode(),
                               file_name="3rhythm_levels.csv", mime="text/csv",
                               icon=":material/download:")
        st.caption(f"The verified dataset has {len(dataset)} reviewed items with their true "
                   "material and the model's scores, for retraining in the notebook. Retraining "
                   "is a separate step: nothing here changes the model in use.")


shell.show("Review", "Tell the system what items really were, so accuracy can be measured", body,
           live=False, paused_note="Paused on this page so nothing moves while you review")
