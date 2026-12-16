"""Reports: summaries and exports for any date range, built only from stored records.

Weight, CO2 and money saved are not reported: the system does not measure them."""
import importlib.util
import io
import zipfile
from datetime import date, datetime, time, timedelta

import pandas as pd
import streamlit as st

import auth
import data
import echobin_db as db
import shell
import ui
from charts import chart

auth.require_login(auth.REPORTS_PAGE)

TS = db.TS_FORMAT


def _range():
    today = date.today()
    picked = st.date_input("Date range", value=(today - timedelta(days=6), today),
                           max_value=today, key="report_range", width=260)
    if not isinstance(picked, (tuple, list)) or len(picked) != 2:
        st.caption("Pick an end date too.")
        return None
    first, last = picked
    start = datetime.combine(first, time.min).strftime(TS)
    end = datetime.combine(last + timedelta(days=1), time.min).strftime(TS)
    return start, end, f"{first:%d %b %Y} to {last:%d %b %Y}"


def _excel(frames):
    """An .xlsx with one sheet per export, only if openpyxl happens to be installed."""
    if not _excel_available():
        return None
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as xl:
        for name, df in frames.items():
            df.to_excel(xl, sheet_name=name[:31], index=False)
    return out.getvalue()


def body():
    with st.container(horizontal=True, vertical_alignment="bottom"):
        rng = _range()
    if rng is None:
        return
    start, end, label = rng
    s = data.get("report_summary", start, end)
    ui.kpis([
        ("Detections", s["total"], f"{s['by_bin']['reject']} rejected"),
        ("Reviewed", s["reviewed"], f"{s['corrected']} corrected"),
        ("Full-bin alerts", s["alerts"], f"{len(s['attention'])} bins need attention now"),
        ("Bins emptied", s["emptied"], "Completed emptying operations"),
    ])

    left, right = st.columns([1.6, 1], gap="small")
    with left, ui.panel("daily", "Detections per day", height="stretch"):
        days = data.get("daily_counts", start, end)
        if days.empty:
            st.caption("No detections in this range.")
        else:
            from theme import bin_colors, colors
            bc = bin_colors()
            chart(days.rename(columns=lambda c: "Rejected" if c == "reject" else c.title()),
                  key="report_daily", height=280,
                  colors=[bc.get(c, colors()["accent"]) for c in days.columns],
                  alt="Detections per day, split by the bin they went to")
    with right, ui.panel("text", "Summary report", height="stretch"):
        text = data.get("report_text", start, end, "3RHYTHM REPORT", label)
        st.code(text, language=None)
        st.caption("The same format the Telegram bot sends with /report. Counts come from "
                   "stored records only.")

    with ui.panel("exports", "Export"):
        frames = {name: data.get("export", name, start, end) for name in db.EXPORTS}
        frames["Verified dataset"] = data.get("verified_dataset", start, end)
        st.dataframe(pd.DataFrame({"Data": list(frames), "Rows": [len(f) for f in frames.values()]}),
                     hide_index=True, width=420, alt="Rows in each export for this date range")
        bundle = io.BytesIO()
        with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as z:
            for name, df in frames.items():
                z.writestr(f"3rhythm_{name.lower().replace(' ', '_')}.csv", df.to_csv(index=False))
            z.writestr("3rhythm_summary.txt", text)
        with st.container(horizontal=True):
            st.download_button("All data (ZIP of CSV files)", bundle.getvalue(),
                               file_name=f"3rhythm_report_{start[:10]}_{end[:10]}.zip",
                               mime="application/zip", icon=":material/folder_zip:",
                               type="primary")
            for name, df in frames.items():
                st.download_button(name, df.to_csv(index=False).encode(),
                                   file_name=f"3rhythm_{name.lower().replace(' ', '_')}.csv",
                                   mime="text/csv", icon=":material/download:",
                                   key=f"export_{name}", disabled=df.empty)
            xlsx = _excel(frames)
            if xlsx:
                st.download_button("Excel workbook", xlsx, file_name="3rhythm_report.xlsx",
                                   icon=":material/table:", key="export_xlsx")
        if not _excel_available():
            st.caption("Excel export appears when the openpyxl package is installed; CSV files "
                       "open in Excel too.")


def _excel_available():
    return importlib.util.find_spec("openpyxl") is not None


shell.show("Reports", "Summaries and exports for any date range, from stored data only", body,
           period=False, live=False,
           paused_note="Reports use the dates you choose and are built when you change them")
