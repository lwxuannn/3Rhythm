"""
Pages and navigation, shared by app.py (laptop) and cloud_app.py (website).

    /             Home          public
    /Login        Sign in       public
    /Dashboard    Overview      admin only, like everything below
    /Bins   /Review   /History   /Performance   /Alerts   /System   /Reports

Every admin page also checks the sign-in itself (auth.require_login), so typing its
address does not get around the password. The folder is called app_pages because Streamlit
shows every file in a folder called "pages" by itself, without this menu.
"""
from pathlib import Path

import streamlit as st

import auth
import data
import theme

HERE = Path(__file__).resolve().parent

MENU = {
    "Monitor": [(auth.DASHBOARD_PAGE, "Overview", ":material/space_dashboard:"),
                (auth.BINS_PAGE, "Bins", ":material/delete:")],
    "Sorting quality": [(auth.REVIEW_PAGE, "Review", ":material/fact_check:"),
                        (auth.HISTORY_PAGE, "History", ":material/history:"),
                        (auth.PERFORMANCE_PAGE, "Performance", ":material/monitoring:")],
    "Operations": [(auth.ALERTS_PAGE, "Alerts", ":material/notifications:"),
                   (auth.SYSTEM_PAGE, "System", ":material/memory:"),
                   (auth.REPORTS_PAGE, "Reports", ":material/summarize:")],
}


def run(fetch=None):
    """fetch: brings new data before an admin page reads it (cloud_app.py: the simulator)."""
    data.fetch = fetch

    def page(path, title, icon=None, **kw):
        return st.Page(str(HERE / path), title=title, icon=icon, **kw)

    public = [page(auth.HOME_PAGE, "Home", default=True), page(auth.LOGIN_PAGE, "Sign in")]
    menu = {group: [page(*entry) for entry in entries] for group, entries in MENU.items()}
    admin = [p for pages in menu.values() for p in pages]
    current = st.navigation(public + admin, position="hidden")
    st.set_page_config(page_title=f"{current.title} | {theme.BRAND}", page_icon="♻️",
                       layout="wide")
    theme.apply()

    if current.title in [p.title for p in admin] and auth.signed_in():
        _sidebar(menu, current)
    current.run()


def _sidebar(menu, current):
    with st.sidebar:
        theme.brand()
        for group, pages in menu.items():
            with st.container(key=f"nav_{group.split()[0].lower()}", gap=None):
                st.caption(group)
                for p in pages:
                    here = p.title == current.title
                    with st.container(key="nav_current" if here else None):
                        st.page_link(p, width="stretch")
        src = theme.data_source()
        if src and not theme.from_simulator():
            # (the address is private: never show it)
            st.html(f'<div class="eb-side-note">Live data from the real {theme.BRAND} '
                    'hardware.</div>')
        elif src:
            st.html(f'<div class="eb-side-note">Live data from the {theme.BRAND} Simulator. '
                    f'<a href="{src["url"]}" target="_blank">Open the simulator</a></div>')
