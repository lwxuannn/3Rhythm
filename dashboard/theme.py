"""
Look and feel shared by every page: light and dark colours, brand, page header, profile and
the light / dark switch. The style rules are in style.css, the light theme of Streamlit's own
controls is in .streamlit/config.toml, and DESIGN.md explains the choices.

The chosen mode is kept in st.session_state["appearance"], so it stays the same when you move
between the homepage, the sign-in page and the admin pages.
"""
import html
from pathlib import Path

import streamlit as st

import auth
import machine

BRAND = "3Rhythm"
CSS_FILE = Path(__file__).resolve().parent / "style.css"
FONT = "Archivo, 'Segoe UI', system-ui, sans-serif"

# The light values repeat .streamlit/config.toml. Dark is its own set, not an inversion.
LIGHT = {
    "name": "light", "page": "#f5f4ef", "surface": "#ffffff", "surface2": "#eceae3",
    "ink": "#1e211f", "muted": "#5e645f", "line": "#e0ded5", "line2": "#c9c7bc",
    "accent": "#1d6a47", "fill": "#1d6a47", "fill-hover": "#17573a", "tint": "#e2ede5",
    "ring": "#1d6a47", "field": "#8b897d", "track": "#e0ded5", "knob": "#ffffff", "seg": "#ffffff",
    "glass": "#dfeae399", "board": "#bcd8cbcc", "foot": "#17392a",
    "ok": "#1d6a47", "warn": "#a8690a", "bad": "#c2382e", "idle": "#8d938e",
    "ok-fill": "#1d6a47", "warn-fill": "#a8690a", "bad-fill": "#c2382e",
    "shadow": "0 1px 2px rgb(40 38 28 / 5%)",
}
DARK = {
    "name": "dark", "page": "#131614", "surface": "#1b1f1d", "surface2": "#272c29",
    "ink": "#eceeea", "muted": "#a3aaa4", "line": "#2d332f", "line2": "#465049",
    "accent": "#72c79a", "fill": "#2a7d56", "fill-hover": "#338f64", "tint": "#203429",
    "ring": "#72c79a", "field": "#6b766f", "track": "#2d332f", "knob": "#eceeea", "seg": "#3c443f",
    "glass": "#e6f5ec12", "board": "#72c79a66", "foot": "#1a2b22",
    "ok": "#5fbd8c", "warn": "#dfa23f", "bad": "#f07f73", "idle": "#7f8781",
    "ok-fill": "#2a7d56", "warn-fill": "#b57a1f", "bad-fill": "#c9473c",
    "shadow": "none",
}

# One fixed colour per bin, only used to tell materials apart (never for status). Checked
# for colour-blind separation on the white and the dark surface.
BIN_COLORS = {
    "light": {"glass": "#2f78b5", "metal": "#bd5f22", "plastic": "#0e8c7c",
              "paper": "#b8890c", "reject": "#7d62b0"},
    "dark": {"glass": "#4a94d4", "metal": "#d0743a", "plastic": "#1f9d8c",
             "paper": "#b98d1f", "reject": "#9479cc"},
}


def is_dark():
    return st.session_state.get("appearance", "Light") == "Dark"


def colors():
    return DARK if is_dark() else LIGHT


def bin_colors():
    return BIN_COLORS["dark" if is_dark() else "light"]


@st.cache_data(show_spinner=False)
def _rules(changed):
    return CSS_FILE.read_text(encoding="utf-8") + machine.stage_css()


def apply():
    """Puts the colours of the current mode and style.css on the page."""
    # tables are drawn in Streamlit's light colours on the page colour: lifted to white, and
    # inverted in dark mode
    variables = {"scheme": colors()["name"], "font": FONT, "dark": int(is_dark()),
                 "table-filter": "brightness(1.067)" + (" invert(.89) hue-rotate(180deg)" if is_dark() else ""),
                 **{k: v for k, v in colors().items() if k != "name"},
                 **{f"m-{k}": v for k, v in bin_colors().items()}}
    root = "".join(f"--{k}:{v};" for k, v in variables.items())
    st.html(f"<style>:root{{{root}}}\n{_rules(CSS_FILE.stat().st_mtime_ns)}</style>")


# ------------------------------------------------------------------ building blocks
def picture(markup, **kw):
    """HTML with an inline SVG. (st.html removes SVG drawings, st.markdown keeps them.)"""
    st.markdown(markup, unsafe_allow_html=True, **kw)


def mark():
    """The logo: three beats of a rhythm."""
    return ('<span class="eb-mark" aria-hidden="true"><svg viewBox="0 0 18 18" fill="#fff">'
            '<rect x="2" y="6" width="3" height="6" rx="1.5"/>'
            '<rect x="7.5" y="1.5" width="3" height="15" rx="1.5"/>'
            '<rect x="13" y="4.5" width="3" height="9" rx="1.5"/></svg></span>')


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
    """Top of every admin page: title on the left, profile and switch on the right."""
    with st.container(key="header", horizontal=True, vertical_alignment="center",
                      horizontal_alignment="distribute"):
        with st.container(width="content"):
            st.html(f'<div class="eb-title"><h1>{html.escape(title)}</h1>'
                    f'<p>{html.escape(subtitle)}</p></div>')
        with st.container(key="header_actions", horizontal=True, width="content",
                          vertical_alignment="center"):
            with st.popover("Admin", icon=":material/person:", key="profile"):
                st.markdown("**Administrator**")
                st.caption("Signed in on this browser tab.")
                if st.button("Open homepage", key="profile_home", icon=":material/home:",
                             width="stretch"):
                    st.switch_page(auth.HOME_PAGE)
                if st.button("Log out", key="profile_logout", icon=":material/logout:",
                             width="stretch"):
                    auth.sign_out()
            appearance_switch()


# ------------------------------------------------------------------ data source
def data_source():
    """What cloud_app.py found out about the simulator or the hardware laptop (None when
    app.py runs on its own)."""
    return st.session_state.get("data_source")


def from_simulator():
    """True only for simulated data; False for real hardware, on the website or a laptop."""
    src = data_source()
    return bool(src) and src.get("kind") != "hardware"


def source_notice():
    """A notice when the simulator or the hardware laptop cannot be reached right now."""
    src = data_source()
    if not src or src.get("ok"):
        return
    last = (f" Showing the last data received ({src['sim_time']} Malaysia time)."
            if src.get("sim_time") else " No data has been received yet.")
    tip = (" Opening the simulator page wakes it up; this takes about a minute."
           if src.get("state") == "waking" else "")
    st.warning(f"**{src['message']}**{last}{tip} The dashboard tries again on every "
               "refresh.", icon=":material/hourglass_top:")
