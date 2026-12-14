"""
Pages and navigation, shared by app.py (laptop) and cloud_app.py (website).

    /            Home        public
    /Login       Sign in     public
    /Dashboard   Dashboard   admin only
    /Alerts      Bin alerts  admin only

Every admin page also checks the sign-in itself (auth.require_login), so typing its
address does not get around the password. The folder is called app_pages because Streamlit
shows every file in a folder called "pages" by itself, without this menu.
"""
from pathlib import Path

import streamlit as st

import auth
import theme

HERE = Path(__file__).resolve().parent

# Choices to keep while the admin visits another page (Streamlit forgets a control's value
# as soon as a page without that control is shown).
KEEP = ("dashboard_period", "live_mode", "refresh_every")


def run(before_admin_page=None):
    """before_admin_page: called before an admin page is shown to a signed-in admin
    (cloud_app.py uses it to fetch new simulator data)."""
    for key in KEEP:
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]

    def page(path, title, icon=None, **kw):
        return st.Page(str(HERE / path), title=title, icon=icon, **kw)

    public = [page(auth.HOME_PAGE, "Home", default=True), page(auth.LOGIN_PAGE, "Sign in")]
    admin = [page(auth.DASHBOARD_PAGE, "Dashboard", ":material/monitoring:"),
             page(auth.ALERTS_PAGE, "Bin alerts", ":material/notifications:")]
    current = st.navigation(public + admin, position="hidden")
    st.set_page_config(page_title=f"{theme.BRAND} · {current.title}", page_icon="♻️",
                       layout="wide")
    theme.apply()

    if current.title in [p.title for p in admin] and auth.signed_in():
        if before_admin_page:
            before_admin_page()
        _sidebar(admin)
    current.run()


def _sidebar(pages):
    with st.sidebar:
        theme.brand()
        for p in pages:
            st.page_link(p)
        src = theme.data_source()
        if src:
            st.html(f'<div class="eb-side-note">Live data from the {theme.BRAND} Simulator. '
                    f'<a href="{src["url"]}" target="_blank">Open the simulator</a></div>')
