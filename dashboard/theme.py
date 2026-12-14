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


def theme_toggle():
    """The sun / moon switch. Put it in the sidebar so every page has it."""
    dark = is_dark()
    st.button("☾  Dark mode" if not dark else "☀  Light mode", key="appearance_toggle",
              help="Switch between light and dark colours", on_click=_toggle,
              use_container_width=True)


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
[data-testid="stSidebarCollapseButton"] svg, [data-testid="stExpandSidebarButton"] svg {{ color: {c['text']}; fill: {c['text']}; }}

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
.eb-bins {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 14px; }}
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

/* ---------- login card */
.eb-login-note {{ color: {c['muted']}; text-align: center; font-size: .9rem; margin-top: .6rem; }}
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
    """What cloud_app.py says about where the data comes from (None when app.py runs alone)."""
    return st.session_state.get("data_source")


def source_pills():
    src = data_source()
    if not src:
        return [("Live data from echobin_host.py", "live")]
    if src["kind"] == "simulation":
        if src.get("ok"):
            return [("SIMULATED DATA", ""), ("Connected to simulation", "live")]
        return [("SIMULATED DATA", ""), ("Simulation not reachable", "off")]
    return [("FAKE DEMO DATA", "")]


def source_banner():
    src = data_source()
    if not src:
        return
    st.markdown(f'<div class="eb-sim-banner">{src["banner"]}</div>', unsafe_allow_html=True)
