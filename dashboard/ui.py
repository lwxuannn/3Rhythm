"""Pieces the admin pages share: number formats, KPI cards, bin levels, rows and panels."""
import html
from datetime import datetime

import pandas as pd
import streamlit as st

import echobin_db as db
from echobin_core.config import settings

FULL_PERCENT = settings.alert_percent   # 80, same as FULL_ALERT_PERCENT in the firmware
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


def panel(key, title, note=None, **kw):
    """A titled card. Use as `with ui.panel(...):`"""
    box = st.container(key=f"card_{key}", border=True, **kw)
    with box:
        st.subheader(title, anchor=False)
        if note:
            st.caption(note)
    return box


def kpis(cards):
    """cards: (label, value, note[, help]). value None is shown as a dash."""
    with st.grid(len(cards), min_column_width=150, gap="small"):
        for label, value, note, *more in cards:
            st.metric(label, value, delta=note, delta_color="off", delta_arrow="off",
                      help=more[0] if more else None, border=True, height="stretch")


def dot(state):
    return f'<span class="eb-dot {state}"></span>'


def swatch(name):
    color = f"var(--m-{name})" if name in db.BIN_ORDER else "var(--accent)"
    return f'<span class="eb-swatch" style="background:{color}"></span>'


def rows(items):
    """items: (name HTML, value HTML, detail HTML or "")."""
    st.html('<div class="eb-rows">' + "".join(
        f'<div class="eb-row"><span class="name">{name}</span><span class="val">{value}</span>'
        + (f'<span class="detail">{detail}</span>' if detail else "") + "</div>"
        for name, value, detail in items) + "</div>")


def bin_status(info):
    """(state, words, percent or None) for one bin's latest reading."""
    if info is None:
        return "", "No reading yet", None
    p = info["percent"]
    if seconds_ago(info["ts"]) > STALE_SECONDS:
        return "", "Sensor silent", p
    if p >= FULL_PERCENT:
        return "bad", "Full, empty now", p
    if p >= WARN_PERCENT:
        return "warn", "Filling up", p
    return "ok", "OK", p


def bin_levels(levels, distance=False):
    """The five bins side by side, filled to their level, with the alert line across them.
    On a phone they become five horizontal bars."""
    out = []
    for name in db.BIN_ORDER:
        info = levels.get(name)
        state, words, p = bin_status(info)
        sub = f"Read {age(info['ts'])}" if info else "Waiting for the sensor"
        if distance and info:
            sub += f"<br>{info['distance_mm']} mm to contents"
        out.append(
            f'<div class="eb-bin {state or "idle"}" style="--p:{max(0, min(100, p or 0))}%">'
            f'<div class="eb-bin-head"><span class="eb-bin-name">{name.title()}</span>'
            f'<span class="eb-bin-pct">{"—" if p is None else f"{p}%"}</span></div>'
            f'<div class="eb-tank"><i></i><b></b></div>'
            f'<div class="eb-bin-foot"><span class="eb-status">{dot(state)}{words}</span>'
            f'<span class="eb-sub">{sub}</span></div></div>')
    st.html(f'<div class="eb-bins">{"".join(out)}</div>')
    st.caption(f"The line marks the {FULL_PERCENT}% alert level.")


def share_bar(counts):
    """Material distribution: one bar split by bin, and a row with the numbers of each."""
    total = int(counts.sum())
    if not total:
        st.caption("No items in this period.")
        return
    label = {n: "Rejected" if n == "reject" else n.title() for n in counts.index}
    st.html('<div class="eb-share" aria-hidden="true">' + "".join(
        f'<i style="flex-grow:{n};background:var(--m-{name}, var(--accent))"></i>'
        for name, n in counts.items() if n) + "</div>")
    rows([(f"{swatch(name)}{esc(label[name])}", f"<b>{n}</b><small>{n / total * 100:.0f}%</small>", "")
          for name, n in counts.items()])


HEALTH_STATE = {"online": "ok", "stale": "warn", "offline": "bad", "error": "bad",
                "unknown": "", "na": ""}


def admin_name():
    """Name recorded with an administrator's action (there is one shared admin password)."""
    return st.session_state.get("admin_name") or "Administrator"
