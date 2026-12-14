"""Small pieces the admin pages share: number formats, KPI tiles, bin status, rows."""
import html
from datetime import datetime

import pandas as pd
import streamlit as st

import echobin_db as db
import theme

FULL_PERCENT = 80      # same as FULL_ALERT_PERCENT in the firmware
WARN_PERCENT = 60
STALE_SECONDS = 180    # readings are stored once a minute, so allow a few missed ones

esc = html.escape


def pct(x):
    return "—" if x is None or pd.isna(x) else f"{x * 100:.1f}%"


def seconds_ago(ts):
    return (datetime.now() - datetime.strptime(ts, db.TS_FORMAT)).total_seconds()


def human_age(seconds):
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f"{seconds} s ago"
    if seconds < 5400:
        return f"{seconds // 60} min ago"
    if seconds < 172800:
        return f"{seconds // 3600} h ago"
    return f"{seconds // 86400} days ago"


def age(ts):
    return human_age(seconds_ago(ts))


def kpis(tiles):
    """tiles: (label, value, note[, tag]). value None means "not available" and is shown
    smaller, so it never looks like a measurement. The tag "Estimate" is highlighted."""
    out = []
    for label, value, note, *tag in tiles:
        chip = ""
        if tag:
            chip = f'<span class="eb-tag{" est" if tag[0] == "Estimate" else ""}">{esc(tag[0])}</span>'
        none = value is None
        out.append(f'<div class="eb-kpi"><div class="eb-kpi-label"><span>{esc(label)}</span>{chip}'
                   f'</div><div class="eb-kpi-value{" none" if none else ""}">'
                   f'{"Not available" if none else esc(str(value))}</div>'
                   f'<div class="eb-kpi-note">{esc(note)}</div></div>')
    st.html(f'<div class="eb-kpis">{"".join(out)}</div>')


def meter(percent, color, line=False):
    width = max(0, min(100, percent or 0))
    return (f'<div class="eb-meter"><i style="width:{width:.0f}%;background:{color}"></i>'
            f'{"<b></b>" if line else ""}</div>')


def rows(items):
    st.html(f'<div class="eb-rows">{"".join(items)}</div>')


def dot(state):
    return f'<span class="eb-dot {state}"></span>'


def swatch(name):
    color = theme.bin_colors().get(name, theme.colors()["accent"])
    return f'<span class="eb-swatch" style="background:{color}"></span>'


def bin_status(info):
    """(state, words, percent or None) for one bin's latest reading."""
    if info is None:
        return "", "No reading yet", None
    p = info["percent"]
    if seconds_ago(info["ts"]) > STALE_SECONDS:
        return "", "Sensor silent", p
    if p >= FULL_PERCENT:
        return "bad", "Full, empty it now", p
    if p >= WARN_PERCENT:
        return "warn", "Filling up", p
    return "ok", "OK", p
