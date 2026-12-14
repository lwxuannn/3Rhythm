"""
Look and feel shared by every dashboard page: light/dark colours, fonts, cards,
sidebar, login form and the light/dark switch.

The chosen mode is kept in st.session_state["appearance"], so it stays the same when
you move between the Dashboard and Alerts pages.
"""
import html

import streamlit as st

LIGHT = {
    "name": "light",
    "page": "#f3f5fa", "surface": "#ffffff", "surface2": "#f6f8fc", "text": "#141a26",
    "muted": "#5a6478", "border": "#e2e7ef", "shadow": "0 1px 2px rgb(16 24 40 / 5%), "
                                                       "0 8px 24px rgb(16 24 40 / 6%)",
    "accent": "#1f6feb", "accent2": "#0f9f8f",
    "hero": "linear-gradient(120deg, #0f766e 0%, #1f6feb 55%, #5b3fd1 100%)",
    "input_bg": "#ffffff", "input_text": "#141a26", "placeholder": "#8a93a6",
    "grid": "#e9edf3",
}
DARK = {
    "name": "dark",
    "page": "#0b1020", "surface": "#141b2e", "surface2": "#1b2440", "text": "#eef2f8",
    "muted": "#a6b0c5", "border": "#28324d", "shadow": "0 1px 2px rgb(0 0 0 / 40%), "
                                                      "0 10px 30px rgb(0 0 0 / 35%)",
    "accent": "#5b9dff", "accent2": "#2dd4bf",
    "hero": "linear-gradient(120deg, #0d4f4a 0%, #173c86 55%, #3b2a8f 100%)",
    "input_bg": "#0f1527", "input_text": "#eef2f8", "placeholder": "#7d88a1",
    "grid": "#222b44",
}

# One fixed colour per bin (identity), from a colour-blind-checked categorical palette.
BIN_COLORS = {
    "light": {"glass": "#257de0", "metal": "#f47230", "plastic": "#00b894",
              "paper": "#f2a600", "reject": "#6a4ce2"},
    "dark": {"glass": "#338ced", "metal": "#e76624", "plastic": "#00a888",
             "paper": "#d28e05", "reject": "#9887ef"},
}
SERIES = {
    "light": ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"],
    "dark": ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef"],
}
# Status colours are only used together with an icon and a word.
STATUS = {"good": "#0aac23", "warning": "#fbb315", "critical": "#dc3c3d", "idle": "#8a93a6"}
FONT = "Inter, 'Segoe UI', system-ui, -apple-system, sans-serif"


def is_dark():
    return st.session_state.get("appearance", "Light") == "Dark"


def colors():
    return DARK if is_dark() else LIGHT


def bin_colors():
    return BIN_COLORS["dark" if is_dark() else "light"]


def series_colors():
    return SERIES["dark" if is_dark() else "light"]


def _toggle():
    st.session_state["appearance"] = "Light" if is_dark() else "Dark"


def _toggle_css(dark):
    """The original sun / moon bubble switch (104 x 48 pill with a sliding white circle)."""
    track = "#343e63" if dark else "#dbe1e9"
    inactive = "#b6c0db" if dark else "#596477"
    active = "#4358b8" if dark else "#9e5100"
    offset = "52px" if dark else "0"
    border = DARK["border"] if dark else LIGHT["border"]
    return f"""
.stApp .st-key-appearance_toggle button {{
    position: relative; isolation: isolate; display: grid; place-items: center;
    width: 104px; height: 48px; min-height: 48px; padding: 0;
    border: 1px solid {border}; border-radius: 999px;
    background: {track}; color: {inactive};
    box-shadow: inset 0 2px 6px rgb(10 20 40 / 25%);
}}
.stApp .st-key-appearance_toggle button:hover {{ border-color: {border}; box-shadow: inset 0 2px 6px rgb(10 20 40 / 25%); }}
.stApp .st-key-appearance_toggle button::before {{
    content: ""; position: absolute; z-index: -1; top: 2px; left: 3px;
    width: 42px; height: 42px; border-radius: 50%;
    background: linear-gradient(#fff, #e9edf5);
    box-shadow: 0 2px 5px rgb(10 20 40 / 28%);
    transform: translateX({offset}); transition: transform 160ms ease-out;
}}
.stApp .st-key-appearance_toggle button p {{
    margin: 0; font: 21px/1 "Segoe UI Symbol", system-ui, sans-serif;
    color: {inactive}; white-space: nowrap;
}}
.stApp .st-key-appearance_toggle button strong {{ color: {active}; font-weight: 600; }}
.stApp .st-key-appearance_toggle button:focus-visible {{ outline: 2px solid #3686e8; outline-offset: 2px; }}
@media (prefers-reduced-motion: reduce) {{
    .stApp .st-key-appearance_toggle button::before {{ transition: none; }}
}}
"""


def _logout():
    st.session_state["signed_in"] = False


def top_bar():
    """Top right of every page: profile (avatar, Admin, signed-in state, Log in / Log out)
    and the light / dark switch. The choice is kept when moving between pages."""
    dark = is_dark()
    signed_in = bool(st.session_state.get("signed_in"))
    with st.container(key="topbar"):
        spacer, profile, switch = st.columns([5, 3.2, 1.25], vertical_alignment="center")
        spacer.container(key="topbar_spacer")
        with profile, st.container(key="profile"):
            who, action = st.columns([1.7, 1], vertical_alignment="center")
            state = ('<span class="eb-dot live"></span> Signed in' if signed_in
                     else '<span class="eb-dot off"></span> Not signed in')
            who.markdown(
                f'<div class="eb-profile"><div class="eb-avatar" aria-hidden="true">'
                f'<svg viewBox="0 0 24 24" width="22" height="22"><circle cx="12" cy="8.5" r="4" '
                f'fill="currentColor"/><path d="M4 20c1.4-4 4.6-6 8-6s6.6 2 8 6" fill="currentColor"/>'
                f'</svg></div><div><div class="eb-profile-name">Admin</div>'
                f'<div class="eb-profile-state">{state}</div></div></div>',
                unsafe_allow_html=True)
            if signed_in:
                action.button("Log out", key="profile_logout", on_click=_logout,
                              use_container_width=True)
            else:
                action.markdown('<a class="eb-login-link" href="#admin-sign-in">Log in</a>',
                                unsafe_allow_html=True)
        with switch:
            icons = "☀\u2003\u2002**☾**" if dark else "**☀**\u2003\u2002☾"
            st.button(icons, key="appearance_toggle", on_click=_toggle,
                      help="Switch to light mode" if dark else "Switch to dark mode")


def _dark_alerts():
    """Streamlit draws its message boxes for a light page; give them dark versions."""
    kinds = {"Error": ("220 60 61", "#ffb3b3"), "Warning": ("251 179 21", "#ffd98a"),
             "Info": ("91 157 255", "#b9d4ff"), "Success": ("10 172 35", "#9ff0ae")}
    return "\n".join(
        f'.stApp [data-testid="stAlertContainer"]:has([data-testid="stAlertContent{k}"]) '
        f"{{ background: rgb({rgb} / 16%); color: {ink}; border: 1px solid rgb({rgb} / 40%); }}"
        for k, (rgb, ink) in kinds.items())


def apply():
    c = colors()
    dark = is_dark()
    st.markdown(
        f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
:root {{ --eb-font: {FONT}; }}
.stApp {{
    color-scheme: {c['name']};
    --text-color: {c['text']};
    --background-color: {c['page']};
    --secondary-background-color: {c['surface2']};
    background: {c['page']};
    color: {c['text']};
    font-family: var(--eb-font);
}}
.stApp, .stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea, .stApp button,
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp [role="tab"], .stApp [role="option"] {{
    font-family: var(--eb-font);
}}
.stApp h1, .stApp h2, .stApp h3, .stApp h4 {{ color: {c['text']}; letter-spacing: -0.01em; }}
.stApp h3 {{ font-size: 1.05rem; font-weight: 650; }}
.stApp p, .stApp li, .stApp label, .stApp [data-testid="stMarkdownContainer"] {{ color: {c['text']}; }}
.stApp [data-testid="stCaptionContainer"], .stApp [data-testid="stCaptionContainer"] p {{ color: {c['muted']}; }}
[data-testid="stHeader"] {{ background: transparent; }}
.block-container {{ padding-top: 2.2rem; max-width: 1320px; }}

/* ---------- sidebar (text must follow the theme, including the page links) */
[data-testid="stSidebar"] {{
    background: {c['surface']};
    border-right: 1px solid {c['border']};
}}
[data-testid="stSidebar"] *:not(svg):not(path):not(button):not(input) {{ color: {c['text']}; }}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p {{ color: {c['muted']}; }}
[data-testid="stSidebarNav"] a, [data-testid="stSidebarNavLink"] {{ border-radius: 10px; }}
[data-testid="stSidebarNav"] a span, [data-testid="stSidebarNavLink"] span {{
    color: {c['text']} !important; font-weight: 550;
}}
[data-testid="stSidebarNav"] a[aria-current="page"], [data-testid="stSidebarNavLink"][aria-current="page"] {{
    background: color-mix(in srgb, {c['accent']} 16%, transparent);
}}
[data-testid="stSidebar"] svg {{ fill: {c['muted']}; }}
[data-testid="stSidebarCollapseButton"] svg, [data-testid="stExpandSidebarButton"] svg,
[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapsedControl"] svg {{ color: {c['text']}; fill: {c['text']}; }}

/* ---------- inputs: password, select, slider, checkbox */
.stApp [data-baseweb="input"], .stApp [data-baseweb="base-input"],
.stApp [data-baseweb="select"] > div, .stApp [data-baseweb="textarea"],
.stApp :is(.stTextInput, .stNumberInput, .stTextArea, .stSelectbox) div:has(> input),
.stApp :is(.stTextInput, .stNumberInput, .stTextArea) div:has(> textarea) {{
    background: {c['input_bg']} !important;
    border-color: {c['border']} !important;
    border-radius: 10px;
}}
.stApp input, .stApp textarea, .stApp [data-baseweb="select"] div {{
    color: {c['input_text']} !important;
    -webkit-text-fill-color: {c['input_text']} !important;
    caret-color: {c['input_text']};
    background-color: transparent;
}}
.stApp input::placeholder, .stApp textarea::placeholder {{
    color: {c['placeholder']} !important;
    -webkit-text-fill-color: {c['placeholder']} !important;
    opacity: 1;
}}
.stApp [data-baseweb="input"] button {{ background: transparent; }}
.stApp [data-testid="InputInstructions"] {{ color: {c['muted']}; }}
.stApp [data-baseweb="input"] button svg {{ fill: {c['muted']}; color: {c['muted']}; }}
[data-baseweb="popover"], [data-baseweb="popover"] [role="listbox"], [data-baseweb="menu"] {{
    background: {c['surface']} !important;
}}
[data-baseweb="popover"] [role="option"], [data-baseweb="popover"] li {{ color: {c['text']} !important; }}
[data-baseweb="popover"] [role="option"]:hover {{ background: {c['surface2']} !important; }}
.stApp [data-testid="stTooltipContent"] {{ color: #141a26; }}

/* ---------- buttons */
.stApp :is(.stButton, .stDownloadButton, .stFormSubmitButton) button {{
    border-radius: 10px;
    border: 1px solid {c['border']};
    background: {c['surface']};
    color: {c['text']};
    font-weight: 600;
    transition: border-color .15s, box-shadow .15s;
}}
.stApp :is(.stButton, .stDownloadButton, .stFormSubmitButton) button p {{ color: {c['text']}; }}
.stApp :is(.stButton, .stDownloadButton, .stFormSubmitButton) button:hover {{
    border-color: {c['accent']};
    box-shadow: 0 0 0 3px color-mix(in srgb, {c['accent']} 18%, transparent);
}}
.stApp .stFormSubmitButton button {{ background: {c['accent']}; border-color: {c['accent']}; }}
.stApp .stFormSubmitButton button p {{ color: #fff; }}

/* ---------- cards */
.stApp [data-testid="stForm"] {{
    background: {c['surface']}; border: 1px solid {c['border']};
    border-radius: 18px; box-shadow: {c['shadow']}; padding: 1.4rem;
}}
.stApp [class*="st-key-card_"] {{
    background: {c['surface']};
    border: 1px solid {c['border']};
    border-radius: 18px;
    box-shadow: {c['shadow']};
    padding: 1.1rem 1.25rem 0.9rem;
}}
.stApp [data-testid="stMetric"] {{
    background: {c['surface']};
    border: 1px solid {c['border']};
    border-radius: 18px;
    box-shadow: {c['shadow']};
    padding: 1rem 1.2rem;
    position: relative;
    overflow: hidden;
}}
.stApp [data-testid="stMetric"]::before {{
    content: ""; position: absolute; inset: 0 auto 0 0; width: 4px;
    background: var(--eb-kpi, {c['accent']});
}}
.stApp [data-testid="stMetricLabel"] p {{ color: {c['muted']}; font-weight: 600; font-size: .85rem; }}
.stApp [data-testid="stMetricValue"] {{ color: {c['text']}; font-weight: 750; font-size: 2rem; }}
.stApp .st-key-kpis [data-testid="stHorizontalBlock"] > :nth-child(1) {{ --eb-kpi: #1f6feb; }}
.stApp .st-key-kpis [data-testid="stHorizontalBlock"] > :nth-child(2) {{ --eb-kpi: #0aac23; }}
.stApp .st-key-kpis [data-testid="stHorizontalBlock"] > :nth-child(3) {{ --eb-kpi: #f18a59; }}
.stApp .st-key-kpis [data-testid="stHorizontalBlock"] > :nth-child(4) {{ --eb-kpi: #6a4ce2; }}

/* ---------- tabs as a pill switch */
.stApp [data-testid="stTabs"] [role="tablist"] {{
    gap: 4px; padding: 4px; width: fit-content; max-width: 100%;
    background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 14px;
}}
.stApp [data-testid="stTabs"] [role="tab"] {{
    border-radius: 10px; padding: 6px 16px; height: auto;
}}
.stApp [data-testid="stTabs"] [role="tab"] p {{ color: {c['muted']}; font-weight: 600; font-size: .95rem; }}
.stApp [data-testid="stTabs"] [role="tab"][aria-selected="true"] {{ background: {c['accent']}; }}
.stApp [data-testid="stTabs"] [role="tab"][aria-selected="true"] p {{ color: #fff; }}
.stApp [data-baseweb="tab-highlight"], .stApp [data-baseweb="tab-border"] {{ display: none; }}

/* ---------- alerts keep readable text in both modes */
.stApp [data-testid="stAlertContainer"] {{ border-radius: 14px; }}
.stApp [data-testid="stAlertContainer"] :is(p, li, span, strong) {{ color: inherit; }}
{_dark_alerts() if dark else ""}
.stApp a {{ color: {c['accent']}; }}
.eb-sim-banner a {{ color: {c['accent']}; font-weight: 600; }}
/* tables are drawn on a canvas in Streamlit's light colours: invert them in dark mode */
{'.stApp [data-testid="stDataFrameResizable"] '
 '{ filter: invert(0.92) hue-rotate(180deg); border-radius: 10px; }' if dark else ''}
.stApp [data-testid="stDataFrame"] {{ border-radius: 10px; overflow: hidden; }}

/* ---------- hero header */
.eb-hero {{
    background: {c['hero']};
    border-radius: 22px;
    padding: 1.6rem 1.8rem;
    color: #fff;
    display: flex; flex-wrap: wrap; gap: 1rem; align-items: center; justify-content: space-between;
    box-shadow: 0 12px 32px rgb(31 111 235 / 22%);
    margin-bottom: 1.2rem;
}}
.eb-hero h1 {{ color: #fff !important; font-size: clamp(1.7rem, 1.3rem + 1.4vw, 2.4rem);
               font-weight: 800; margin: 0; padding: 0; }}
.eb-hero p {{ color: rgb(255 255 255 / 85%) !important; margin: .25rem 0 0; font-size: 1rem; }}
.eb-pills {{ display: flex; gap: .5rem; flex-wrap: wrap; }}
.eb-pill {{
    display: inline-flex; align-items: center; gap: .45rem;
    background: rgb(255 255 255 / 16%); border: 1px solid rgb(255 255 255 / 30%);
    color: #fff; border-radius: 999px; padding: .35rem .8rem; font-size: .85rem; font-weight: 600;
    backdrop-filter: blur(4px);
}}
.eb-dot {{ width: 9px; height: 9px; border-radius: 50%; display: inline-block; }}
.eb-dot.live {{ background: #4ade80; box-shadow: 0 0 0 0 rgb(74 222 128 / 70%); animation: eb-pulse 1.8s infinite; }}
.eb-dot.off {{ background: #fbbf24; }}
@keyframes eb-pulse {{ 0% {{ box-shadow: 0 0 0 0 rgb(74 222 128 / 60%); }}
                       70% {{ box-shadow: 0 0 0 9px rgb(74 222 128 / 0%); }}
                       100% {{ box-shadow: 0 0 0 0 rgb(74 222 128 / 0%); }} }}
@media (prefers-reduced-motion: reduce) {{ .eb-dot.live {{ animation: none; }} }}
.eb-sim-banner {{
    border: 1px dashed {c['accent']}; background: color-mix(in srgb, {c['accent']} 8%, {c['surface']});
    color: {c['text']}; border-radius: 14px; padding: .7rem 1rem; margin-bottom: 1rem; font-size: .92rem;
}}
.eb-sim-banner b {{ color: {c['text']}; }}

/* ---------- bin tanks */
.eb-bins {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(112px, 1fr)); gap: 14px; }}
.eb-bin {{
    background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 18px;
    box-shadow: {c['shadow']}; padding: 1rem; display: flex; flex-direction: column; gap: .6rem;
}}
.eb-bin-head {{ display: flex; justify-content: space-between; align-items: baseline; }}
.eb-bin-name {{ font-weight: 700; color: {c['text']}; display: flex; align-items: center; gap: .45rem; }}
.eb-swatch {{ width: 10px; height: 10px; border-radius: 3px; display: inline-block; }}
.eb-bin-pct {{ font-weight: 800; font-size: 1.6rem; color: {c['text']}; }}
.eb-tank {{
    position: relative; height: 130px; border-radius: 14px; overflow: hidden;
    background: {c['surface2']}; border: 1px solid {c['border']};
}}
.eb-tank-fill {{ position: absolute; left: 0; right: 0; bottom: 0; border-radius: 0 0 13px 13px;
                 transition: height .6s ease; }}
.eb-tank-line {{ position: absolute; left: 0; right: 0; border-top: 2px dashed {STATUS['critical']}; }}
.eb-tank-line span {{ position: absolute; right: 6px; top: -1.2rem; font-size: .7rem; font-weight: 700;
                      color: {c['muted']}; }}
.eb-chip {{ font-size: .8rem; font-weight: 650; color: {c['text']}; display: flex; align-items: center; gap: .4rem; }}
.eb-sub {{ font-size: .75rem; color: {c['muted']}; }}

/* ---------- recent drops feed */
.eb-feed {{ display: flex; flex-direction: column; gap: 8px; }}
.eb-drop {{
    display: grid; grid-template-columns: 1fr auto; gap: .2rem .8rem; align-items: center;
    padding: .55rem .75rem; border-radius: 12px; background: {c['surface2']}; border: 1px solid {c['border']};
}}
.eb-drop b {{ color: {c['text']}; }}
.eb-drop small {{ color: {c['muted']}; }}
.eb-bar {{ height: 6px; border-radius: 4px; background: {c['border']}; overflow: hidden; grid-column: 1 / -1; }}
.eb-bar > i {{ display: block; height: 100%; border-radius: 4px; }}

/* ---------- top bar: profile + switch */
{_toggle_css(dark)}
.stApp .st-key-topbar {{ margin-bottom: .2rem; }}
.stApp .st-key-topbar [data-testid="stColumn"]:last-child [data-testid="stButton"] {{
    display: flex; justify-content: flex-end;
}}
.stApp .st-key-profile {{
    background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 999px;
    box-shadow: {c['shadow']}; padding: 4px 6px 4px 6px;
}}
.eb-profile {{ display: flex; align-items: center; gap: .6rem; }}
.eb-avatar {{
    width: 38px; height: 38px; border-radius: 50%; display: grid; place-items: center; flex: none;
    background: {c['hero']}; color: #fff;
}}
.eb-profile-name {{ font-weight: 700; color: {c['text']}; line-height: 1.1; }}
.eb-profile-state {{ font-size: .78rem; color: {c['muted']}; display: flex; align-items: center; gap: .35rem; }}
.stApp .st-key-profile_logout button {{ border-radius: 999px; min-height: 36px; }}
.stApp .st-key-profile [data-testid="stHorizontalBlock"] {{ flex-wrap: nowrap; }}
.stApp .st-key-profile [data-testid="stColumn"] {{ min-width: 0; }}
.eb-login-link {{
    display: block; white-space: nowrap; text-align: center; border-radius: 999px; padding: .45rem .8rem;
    background: {c['accent']}; color: #fff !important; font-weight: 650; text-decoration: none;
}}

/* ---------- sign-in card: same width and corners as the title card */
.stApp .st-key-login_card {{
    background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 22px;
    box-shadow: {c['shadow']}; padding: 1.4rem 1.8rem; overflow: hidden;
}}
.stApp .st-key-login_card [data-testid="stForm"] {{
    border: none; box-shadow: none; padding: 0; background: transparent;
}}
.eb-login-art {{
    border-radius: 18px; background: {c['surface2']}; border: 1px solid {c['border']};
    padding: .6rem; height: 100%;
}}
.eb-login-art svg {{ width: 100%; height: auto; display: block; }}
.eb-login-note {{ color: {c['muted']}; font-size: .9rem; margin-top: .6rem; }}
.eb-login-note b {{ color: {c['text']}; }}

/* ---------- dashboard controls card */
.stApp .st-key-card_controls h3 {{ margin-bottom: .2rem; }}
.eb-ctrl-value {{
    display: inline-block; margin: -.3rem 0 .4rem; padding: .15rem .6rem; border-radius: 999px;
    background: {c['surface2']}; border: 1px solid {c['border']}; font-size: .82rem;
    font-weight: 650; color: {c['text']};
}}
.eb-ctrl-meta {{ font-size: .8rem; color: {c['muted']}; line-height: 1.5; }}
.eb-ctrl-meta b {{ color: {c['text']}; }}
.stApp .stSlider [data-baseweb="slider"] div[role="slider"] {{ box-shadow: 0 0 0 4px color-mix(in srgb, {c['accent']} 25%, transparent); }}
.stApp .stSlider :is(p, div) {{ color: {c['text']}; }}
.eb-source-note {{ font-size: .82rem; color: {c['muted']}; margin: -.4rem 0 .9rem .2rem; }}
.eb-source-note a {{ color: {c['accent']}; }}
@media (max-width: 640px) {{
    .stApp [data-testid="stColumn"]:has(.st-key-card_controls) {{ order: -1; }}
    .stApp [data-testid="stColumn"]:has(> div > .st-key-topbar_spacer),
    .stApp [data-testid="stColumn"]:has(.st-key-topbar_spacer) {{ display: none; }}
    .stApp .st-key-topbar [data-testid="stHorizontalBlock"] {{ flex-wrap: nowrap; gap: .6rem; }}
    .stApp .st-key-topbar [data-testid="stColumn"] {{ min-width: 0; width: auto; flex: 1 1 auto; }}
    .stApp .st-key-topbar [data-testid="stColumn"]:has(.st-key-appearance_toggle) {{ flex: 0 0 110px; }}
}}
</style>
""",
        unsafe_allow_html=True,
    )


def hero(title, subtitle, pills=()):
    """Big gradient header. pills = [(text, state)] where state is 'live', 'off' or ''."""
    chips = ""
    for text, state in pills:
        dot = f'<span class="eb-dot {state}"></span>' if state else ""
        chips += f'<span class="eb-pill">{dot}{html.escape(text)}</span>'
    st.markdown(
        f'<div class="eb-hero"><div><h1>{html.escape(title)}</h1>'
        f"<p>{html.escape(subtitle)}</p></div>"
        f'<div class="eb-pills">{chips}</div></div>',
        unsafe_allow_html=True)


def data_source():
    """What cloud_app.py found out about the simulator (None when app.py runs on its own)."""
    return st.session_state.get("data_source")


def status_pills():
    """Connection state and the time of the last real update (simulator clock, Malaysia time)."""
    src = data_source()
    if not src:
        from datetime import datetime
        return [("Live data from echobin_host.py", "live"),
                (f"Updated {datetime.now():%H:%M:%S}", "")]
    updated = (f"Updated {src['sim_time'][11:]}" if src.get("sim_time")
               else "No data received yet")
    if src.get("ok"):
        return [("Connected to the simulator", "live"), (updated, "")]
    if src.get("state") == "not_ready":
        return [("Simulator needs an update", "off"), (updated, "")]
    return [("Waking up the simulator", "off"), (updated, "")]


def source_note():
    """One small line under the title: where the data comes from, plus a notice when the
    simulator cannot be reached right now."""
    src = data_source()
    if not src:
        return
    link = html.escape(src["url"])
    st.markdown(f'<div class="eb-source-note">Source: 3Rhythm Simulator · '
                f'<a href="{link}" target="_blank">{link}</a></div>', unsafe_allow_html=True)
    if not src.get("ok"):
        last = (f" Showing the last data received ({src['sim_time']} Malaysia time)."
                if src.get("sim_time") else " No data has been received yet.")
        tip = (" Opening the simulator page wakes it up; this takes about a minute."
               if src.get("state") == "waking" else "")
        st.warning(f"**{src['message']}**{last}{tip} The dashboard tries again on every "
                   "refresh.", icon="⏳")


def login_art():
    """Inline SVG for the sign-in card: an item dropping, sound waves, five bins."""
    c, bc = colors(), bin_colors()
    names = ["glass", "metal", "plastic", "paper", "reject"]
    bins = ""
    for i, n in enumerate(names):
        x = 22 + i * 74
        fill = [0.55, 0.3, 0.72, 0.42, 0.18][i]
        h = 120 * fill
        bins += (f'<g><rect x="{x}" y="200" width="60" height="120" rx="10" fill="{c["surface"]}" '
                 f'stroke="{bc[n]}" stroke-width="3"/>'
                 f'<rect x="{x + 4}" y="{316 - h:.0f}" width="52" height="{h:.0f}" rx="7" '
                 f'fill="{bc[n]}" opacity=".85"/>'
                 f'<rect x="{x - 4}" y="192" width="68" height="12" rx="6" fill="{bc[n]}"/>'
                 f'<text x="{x + 30}" y="344" text-anchor="middle" font-size="13" '
                 f'font-family="Inter, sans-serif" font-weight="600" fill="{c["muted"]}">'
                 f'{n.title()}</text></g>')
    waves = "".join(
        f'<path d="M{200 - r} 128 Q200 {128 - r * 0.55} {200 + r} 128" fill="none" '
        f'stroke="{c["accent"]}" stroke-width="3" stroke-linecap="round" opacity="{o}"/>'
        for r, o in ((34, .9), (56, .6), (78, .35)))
    return (f'<div class="eb-login-art"><svg viewBox="0 0 400 360" role="img" '
            f'aria-label="An item drops onto the boards, its sound is analysed and it is '
            f'sorted into one of five bins">'
            f'<rect x="120" y="128" width="160" height="10" rx="5" fill="{c["border"]}"/>'
            f'{waves}'
            f'<g><rect x="185" y="40" width="30" height="58" rx="9" fill="{bc["plastic"]}"/>'
            f'<rect x="192" y="30" width="16" height="14" rx="4" fill="{bc["plastic"]}"/>'
            f'<path d="M178 18 v14 M222 18 v14 M200 6 v12" stroke="{c["muted"]}" '
            f'stroke-width="3" stroke-linecap="round"/></g>'
            f'<path d="M200 150 C200 170 {22 + 2 * 74 + 30} 170 {22 + 2 * 74 + 30} 186" '
            f'fill="none" stroke="{c["muted"]}" stroke-width="2.5" stroke-dasharray="6 6"/>'
            f'{bins}</svg></div>')
