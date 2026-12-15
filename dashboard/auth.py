"""Admin sign-in, shared by every admin page."""
import hmac
import os
import time

import streamlit as st

DEFAULT_PASSWORD = "demo"   # used when ECHOBIN_ADMIN_PASSWORD is not set

HOME_PAGE = "app_pages/Home.py"
LOGIN_PAGE = "app_pages/Login.py"
DASHBOARD_PAGE = "app_pages/Dashboard.py"
BINS_PAGE = "app_pages/Bins.py"
REVIEW_PAGE = "app_pages/Review.py"
PERFORMANCE_PAGE = "app_pages/Performance.py"
ALERTS_PAGE = "app_pages/Alerts.py"
SYSTEM_PAGE = "app_pages/System.py"
HISTORY_PAGE = "app_pages/History.py"
REPORTS_PAGE = "app_pages/Reports.py"


def _password():
    """ECHOBIN_ADMIN_PASSWORD (or the website secret of the same name) replaces the default;
    stray quotes or spaces around it are ignored."""
    password = os.environ.get("ECHOBIN_ADMIN_PASSWORD", "").strip().strip('"').strip("'")
    return password or DEFAULT_PASSWORD


def signed_in():
    return bool(st.session_state.get("signed_in"))


def require_login(page):
    """First line of every admin page. Visitors who are not signed in go to the sign-in
    page, and come back to `page` afterwards."""
    if not signed_in():
        st.session_state["after_login"] = page
        st.switch_page(LOGIN_PAGE)
        st.stop()


def try_sign_in(entered):
    if hmac.compare_digest(entered.strip().encode(), _password().encode()):
        st.session_state["signed_in"] = True
        return True
    time.sleep(1)                                   # slow down password guessing
    return False


def sign_out():
    """Ends the admin session and goes back to the public homepage."""
    st.session_state["signed_in"] = False
    st.session_state.pop("after_login", None)
    st.switch_page(HOME_PAGE)
