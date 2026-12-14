"""Review tab: tell the dashboard what items really were, and see the verified results."""
import pandas as pd
import streamlit as st

import echobin_db as db
import ui


def _clean(value):
    return None if pd.isna(value) or value == "" else value


def _reload():
    """Fetch the review table again on this or the next run. The table is otherwise kept
    still, so a live refresh never moves rows while somebody is editing."""
    st.session_state.pop("review_ids", None)
    st.session_state["review_ver"] = st.session_state.get("review_ver", 0) + 1


def quick_review(conn):
    st.subheader("Check the next item")
    skipped = st.session_state.setdefault("review_skipped", [])
    item = db.next_to_review(conn, skipped)
    if item is None:
        st.caption("No more items to check, apart from the ones you skipped." if skipped
                   else "There are no items waiting to be checked.")
        if skipped and st.button("Show skipped items again", key="review_unskip"):
            st.session_state["review_skipped"] = []
            st.rerun()
        return
    ui.rows([f'<div class="eb-row"><span class="name">{ui.swatch(item["predicted"])}'
             f'The model heard {ui.esc(item["predicted"])}</span>'
             f'<span class="val">{item["confidence"] * 100:.0f}% confident</span>'
             f'<small class="wide">Item {item["id"]}, {item["ts"]}, sent to the '
             f'{ui.esc(item["sent_to_bin"])} bin</small></div>'])
    st.write("What was it really?")
    with st.container(key="review_answers", horizontal=True, gap="small"):
        # the item id is part of each key, so a late click can never label a newer item
        for m in db.MATERIALS:
            if st.button(m.title(), key=f"answer_{m}_{item['id']}"):
                db.save_reviews(conn, [(item["id"], m)])
                _reload()
                st.rerun()
        if st.button("Skip", key=f"answer_skip_{item['id']}"):
            skipped.append(item["id"])
            st.rerun()


def table(conn):
    st.subheader("Review and correct")
    with st.container(horizontal=True, vertical_alignment="bottom"):
        show = st.selectbox("Show", list(db.REVIEW_FILTERS), key="review_show", width=220,
                            on_change=_reload)
        st.button("Load the newest 50", key="review_load", icon=":material/refresh:",
                  on_click=_reload)
    if "review_ids" not in st.session_state:
        st.session_state["review_ids"] = db.recent_ids(conn, 50, show)
    shown = db.detections_by_ids(conn, st.session_state["review_ids"])
    if shown.empty:
        st.caption("No items to show here.")
        _reload()                                   # nothing to protect: look again next time
        return
    data = pd.DataFrame({
        "id": shown["id"], "Time": shown["ts"], "Model guess": shown["predicted"],
        "Confidence (%)": (shown["confidence"] * 100).round().astype(int),
        "Sent to bin": shown["sent_to_bin"],
        "True material": shown["true_label"].astype(object).where(shown["true_label"].notna(), None),
    })
    with st.form("review_form"):
        edited = st.data_editor(
            data, hide_index=True, width="stretch",
            disabled=["id", "Time", "Model guess", "Confidence (%)", "Sent to bin"],
            column_config={
                "id": st.column_config.NumberColumn("Item", width="small"),
                "True material": st.column_config.SelectboxColumn(
                    "True material", options=db.MATERIALS, required=False),
                "Confidence (%)": st.column_config.ProgressColumn(
                    "Confidence (%)", format="%d%%", min_value=0, max_value=100),
            },
            key=f"review_editor_{st.session_state.get('review_ver', 0)}")
        save = st.form_submit_button("Save corrections", type="primary")
    st.caption("Double-click a cell under True material to set, change or clear it, then save.")
    if save:
        changes = [(int(i), _clean(after)) for i, before, after in
                   zip(data["id"], data["True material"], edited["True material"])
                   if _clean(before) != _clean(after)]
        if changes:
            db.save_reviews(conn, changes)
            _reload()
            st.rerun()
        else:
            st.info("Nothing changed.")


def show(conn, period):
    cm = db.confusion(conn, period.start)
    left, right = st.columns([1, 1.1], gap="small")
    with left, st.container(key="card_quick", height="stretch"):
        quick_review(conn)
    with right, st.container(key="card_verified", height="stretch"):
        st.subheader("Verified accuracy by material")
        acc = db.accuracy_by_material(cm)
        if acc.empty:
            st.caption("Nothing has been checked in this period yet. The system cannot see what an "
                       "item really was, so accuracy appears only after you check some items.")
        else:
            ui.rows([f'<div class="eb-row"><span class="name">{ui.swatch(r.material)}'
                     f'{r.material.title()}</span><span class="val"><b>{r.rate * 100:.0f}%</b> '
                     f'<small>{r.correct} of {r.reviewed} in the right bin</small></span></div>'
                     for r in acc.itertuples()])
    with st.container(key="card_table"):
        table(conn)

    if cm.values.sum():
        with st.container(key="card_confusion"):
            st.subheader("Where checked items ended up")
            st.dataframe(cm.rename(index=str.title, columns=str.title), width="stretch")
            st.caption("Rows are the true material, columns the bin. Correct sorts are where both "
                       "names match. Reject means the item was held back for manual checking.")

    with st.container(key="card_export"):
        st.subheader("Export")
        with st.container(horizontal=True):
            st.download_button("Items (CSV)", db.detections(conn).to_csv(index=False).encode(),
                               file_name="3rhythm_drops.csv", mime="text/csv",
                               icon=":material/download:")
            st.download_button("Bin levels (CSV)", db.levels(conn).to_csv(index=False).encode(),
                               file_name="3rhythm_levels.csv", mime="text/csv",
                               icon=":material/download:")
