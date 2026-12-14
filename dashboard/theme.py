"""
Look and feel shared by every page: light / dark colours, brand, page header, admin
profile and the light / dark switch. The style rules themselves are in style.css.

The chosen mode is kept in st.session_state["appearance"], so it stays the same when
you move between the homepage, the sign-in page and the admin pages.
"""
import html
import math
from datetime import datetime
from pathlib import Path

import streamlit as st

BRAND = "3Rhythm"
CSS_FILE = Path(__file__).resolve().parent / "style.css"
FONT = "Inter, -apple-system, 'Segoe UI', system-ui, sans-serif"
FONT_URL = "https://fonts.googleapis.com/css2?family=Inter:wght@400..700&display=swap"

# Used by the charts and, as CSS variables, by style.css (text = --ink, border = --line).
LIGHT = {
    "name": "light", "page": "#f5f5f7", "surface": "#ffffff", "surface2": "#ececf0",
    "text": "#1d1d1f", "muted": "#62626a", "border": "#e4e4e9", "line2": "#d3d3da",
    "grid": "#ececf0", "input": "#ffffff", "accent": "#0066cc", "seg": "#ffffff",
    "fill": "#0066cc", "fill_hover": "#0058b0", "tint": "#e3eefa", "ring": "#0066cc66",
    "track": "#e3e3e8", "knob": "#ffffff", "sun": "#9a5b00", "moon": "#6b6b74",
    "shadow": "0 1px 2px rgb(0 0 0 / 3%), 0 6px 20px rgb(0 0 0 / 4%)",
    "good": "#1e8e3e", "warn": "#d98200", "bad": "#d1343a", "idle": "#9a9aa3",
}
DARK = {
    "name": "dark", "page": "#101012", "surface": "#1c1c1e", "surface2": "#2a2a2d",
    "text": "#f5f5f7", "muted": "#a5a5ad", "border": "#2e2e32", "line2": "#424248",
    "grid": "#2e2e32", "input": "#141416", "accent": "#58a6ff", "seg": "#48484d",
    "fill": "#0a6fdb", "fill_hover": "#2381e6", "tint": "#1d3350", "ring": "#58a6ff80",
    "track": "#2f3036", "knob": "#f2f2f5", "sun": "#a5a5ad", "moon": "#2b3f86",
    "shadow": "0 1px 2px rgb(0 0 0 / 30%)",
    "good": "#3fbf5f", "warn": "#f0a030", "bad": "#ff6b6b", "idle": "#7c7c85",
}

# One fixed colour per bin (identity), from a colour-blind-checked categorical palette.
BIN_COLORS = {
    "light": {"glass": "#257de0", "metal": "#f47230", "plastic": "#00b894",
              "paper": "#f2a600", "reject": "#6a4ce2"},
    "dark": {"glass": "#338ced", "metal": "#e76624", "plastic": "#00a888",
             "paper": "#d28e05", "reject": "#9887ef"},
}


def is_dark():
    return st.session_state.get("appearance", "Light") == "Dark"


def colors():
    return DARK if is_dark() else LIGHT


def bin_colors():
    return BIN_COLORS["dark" if is_dark() else "light"]


def apply():
    """Loads the font, the colour variables of the current mode and style.css."""
    c = colors()
    variables = {
        "ink": c["text"], "line": c["border"], "scheme": c["name"], "font": FONT,
        "dark": 1 if is_dark() else 0,                 # moves the switch's knob
        "table-filter": "invert(.9) hue-rotate(180deg)" if is_dark() else "none",
        **{k.replace("_", "-"): v for k, v in c.items() if k not in ("name", "text", "border")},
    }
    root = "".join(f"--{k}:{v};" for k, v in variables.items())
    st.markdown(f"<style>@import url('{FONT_URL}');\n:root{{{root}}}\n"
                f"{CSS_FILE.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)


# ------------------------------------------------------------------ building blocks
def picture(markup, **kw):
    """HTML with an inline SVG. (st.html removes SVG drawings, st.markdown keeps them.)"""
    st.markdown(markup, unsafe_allow_html=True, **kw)


def mark():
    """The logo: three beats of a rhythm."""
    return ('<div class="eb-mark" aria-hidden="true"><svg viewBox="0 0 18 18" fill="#fff">'
            '<rect x="2" y="6" width="3.2" height="6" rx="1.6"/>'
            '<rect x="7.4" y="1.5" width="3.2" height="15" rx="1.6"/>'
            '<rect x="12.8" y="4.5" width="3.2" height="9" rx="1.6"/></svg></div>')


def brand():
    picture(f'<div class="eb-brand">{mark()}<span>{BRAND}</span></div>')


def _toggle():
    st.session_state["appearance"] = "Light" if is_dark() else "Dark"


def appearance_switch():
    st.button("Switch to light mode" if is_dark() else "Switch to dark mode",
              key="appearance_toggle", on_click=_toggle)


def public_bar():
    """Top of the homepage and the sign-in page: logo and light / dark switch."""
    with st.container(key="public_bar", horizontal=True, vertical_alignment="center",
                      horizontal_alignment="distribute"):
        with st.container(width="content"):
            brand()
        appearance_switch()


def page_header(title, subtitle):
    """Top of every admin page: title and data status, profile with Log out, switch.
    Returns True when Log out was pressed."""
    pills = "".join(f'<span class="eb-pill"><span class="eb-dot {state}"></span>'
                    f'{html.escape(text)}</span>' for text, state in status_pills())
    with st.container(key="header", horizontal=True, vertical_alignment="top",
                      horizontal_alignment="distribute"):
        with st.container(width="content"):
            st.html(f'<div class="eb-title"><h1>{html.escape(title)}</h1>'
                    f'<p>{html.escape(subtitle)}</p><div class="eb-pills">{pills}</div></div>')
        with st.container(key="header_actions", horizontal=True, width="content",
                          vertical_alignment="center"):
            with st.container(key="profile", horizontal=True, width="content",
                              vertical_alignment="center"):
                picture('<div class="eb-who"><span class="eb-avatar" aria-hidden="true">'
                        '<svg viewBox="0 0 24 24" fill="currentColor"><circle cx="12" cy="8" r="4"/>'
                        '<path d="M4.5 20a7.5 7.5 0 0 1 15 0z"/></svg></span>Admin</div>',
                        width="content")
                logout = st.button("Log out", key="profile_logout")
            appearance_switch()
    return logout


# ------------------------------------------------------------------ data source
def data_source():
    """What cloud_app.py found out about the simulator (None when app.py runs on its own)."""
    return st.session_state.get("data_source")


def status_pills():
    """Where the data comes from and when it last arrived, as (text, dot state)."""
    src = data_source()
    if not src:
        return [("Reading files from echobin_host.py", ""),
                (f"Page refreshed {datetime.now():%H:%M:%S}", "")]
    updated = (f"Last update {src['sim_time'][11:]}" if src.get("sim_time")
               else "No data received yet")
    if src.get("ok"):
        return [("Connected to the simulator", "ok"), (updated, "")]
    if src.get("state") == "not_ready":
        return [("Simulator needs an update", "warn"), (updated, "")]
    return [("Waiting for the simulator", "warn"), (updated, "")]


def source_notice():
    """A notice when the simulator cannot be reached right now."""
    src = data_source()
    if not src or src.get("ok"):
        return
    last = (f" Showing the last data received ({src['sim_time']} Malaysia time)."
            if src.get("sim_time") else " No data has been received yet.")
    tip = (" Opening the simulator page wakes it up; this takes about a minute."
           if src.get("state") == "waking" else "")
    st.warning(f"**{src['message']}**{last}{tip} The dashboard tries again on every "
               "refresh.", icon=":material/hourglass_top:")


# ------------------------------------------------------------------ homepage picture
def _bars(x0, width, mid, height, count):
    """The shape of an impact sound: quiet, a sharp hit, then ringing that fades."""
    step, out = width / count, []
    for i in range(count):
        t, hit = i / (count - 1), 0.16
        if t < hit:
            level = 0.04 + 0.03 * abs(math.sin(i * 1.7))
        else:
            fade = math.exp(-4.2 * (t - hit))
            level = 0.04 + 0.96 * fade * (0.55 + 0.45 * abs(math.cos(i * 1.15)))
        h = max(3, level * height)
        out.append(f'<rect x="{x0 + i * step:.1f}" y="{mid - h / 2:.1f}" width="{step * .5:.1f}" '
                   f'height="{h:.1f}" rx="{step * .25:.1f}" opacity="{0.35 + 0.65 * level:.2f}" '
                   f'style="animation-delay:{i * 14}ms"/>')
    return "".join(out)


def sound_to_bins():
    """One impact sound on the left, the five compartments on the right. The same HTML is
    sent in light and dark mode so switching does not restart the drawing."""
    bins, hit = ["glass", "metal", "plastic", "paper", "reject"], "glass"
    wide, narrow = [_bars(10, 560, 150, 210, 58)], [_bars(10, 340, 70, 120, 34)]
    for name in sorted(bins, key=lambda n: n == hit):      # the chosen path is drawn on top
        i, on = bins.index(name), name == hit
        path = 'class="on" pathLength="1"' if on else ""
        text = 'class="hit"' if on else ""
        dot = BIN_COLORS["light"][name]
        y, x = 38 + i * 56, 36 + i * 72
        wide.append(f'<path {path} d="M582 150 C690 150 700 {y} 826 {y}"/>'
                    f'<circle cx="842" cy="{y}" r="8" fill="{dot}"/>'
                    f'<text {text} x="864" y="{y + 6}" font-size="17">{name.title()}</text>')
        narrow.append(f'<path {path} d="M180 138 C180 180 {x} 168 {x} 208"/>'
                      f'<circle cx="{x}" cy="220" r="6.5" fill="{dot}"/>'
                      f'<text {text} x="{x}" y="248" font-size="13.5" '
                      f'text-anchor="middle">{name.title()}</text>')
    label = ("Illustration: the sound of an item landing is recognised and the item is sent to "
             "one of five compartments: glass, metal, plastic, paper or reject")
    return (f'<div class="eb-flow" role="img" aria-label="{label}">'
            f'<svg class="wide" viewBox="0 0 960 300">{"".join(wide)}</svg>'
            f'<svg class="narrow" viewBox="0 0 360 262">{"".join(narrow)}</svg></div>')
