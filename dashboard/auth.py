"""Admin sign-in, shared by every admin page."""
import hmac
import os
import time

import streamlit as st

DEFAULT_PASSWORD = "demo"   # used when ECHOBIN_ADMIN_PASSWORD is not set

HOME_PAGE = "app_pages/Home.py"
LOGIN_PAGE = "app_pages/Login.py"
DASHBOARD_PAGE = "app_pages/Dashboard.py"
ALERTS_PAGE = "app_pages/Alerts.py"


def _password():
    """(password, using_default). ECHOBIN_ADMIN_PASSWORD (or the website secret of the same
    name) replaces the default; stray quotes or spaces around it are ignored."""
    password = os.environ.get("ECHOBIN_ADMIN_PASSWORD", "").strip().strip('"').strip("'")
    return (password, False) if password else (DEFAULT_PASSWORD, True)


def default_password_hint():
    """The demo password while no own password is set, otherwise None."""
    password, using_default = _password()
    return password if using_default else None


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
    password, _ = _password()
    if hmac.compare_digest(entered.strip().encode(), password.encode()):
        st.session_state["signed_in"] = True
        return True
    time.sleep(1)                                   # slow down password guessing
    return False


def sign_out():
    """Ends the admin session and goes back to the public homepage."""
    st.session_state["signed_in"] = False
    st.session_state.pop("after_login", None)
    st.switch_page(HOME_PAGE)
