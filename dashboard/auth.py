"""Admin sign-in, shared by the Dashboard and Bin alerts pages."""
import hmac
import os
import time

import streamlit as st

import theme

DEFAULT_PASSWORD = "demo"   # used when ECHOBIN_ADMIN_PASSWORD is not set


def _password():
    """(password, using_default). ECHOBIN_ADMIN_PASSWORD (or the website secret of the same
    name) replaces the default; stray quotes or spaces around it are ignored."""
    password = os.environ.get("ECHOBIN_ADMIN_PASSWORD", "").strip().strip('"').strip("'")
    return (password, False) if password else (DEFAULT_PASSWORD, True)


def require_login(title, subtitle):
    """Shows the sign-in card and stops the page until the admin has signed in."""
    if st.session_state.get("signed_in"):
        return
    password, using_default = _password()
    theme.hero(title, subtitle, theme.status_pills())
    with st.container(key="login_card"):
        art, form = st.columns([1.1, 1], gap="large", vertical_alignment="center")
        art.markdown(theme.login_art(), unsafe_allow_html=True)
        with form:
            st.markdown('<h3 id="admin-sign-in">🔐 Admin sign-in</h3>', unsafe_allow_html=True)
            st.caption("Sign in to see live sorting results, bin levels and alerts from the "
                       "EchoBin simulator.")
            with st.form("login"):
                entered = st.text_input("Admin password", type="password",
                                        placeholder="Enter the admin password")
                go = st.form_submit_button("Sign in", use_container_width=True)
            note = (f"Demo password: <b>{DEFAULT_PASSWORD}</b>" if using_default
                    else "For the EchoBin team only.")
            st.markdown(f'<div class="eb-login-note">{note}</div>', unsafe_allow_html=True)
            if go:
                if hmac.compare_digest(entered.strip().encode(), password.encode()):
                    st.session_state["signed_in"] = True
                    st.rerun()
                time.sleep(1)                       # slow down password guessing
                st.error("Wrong password.")
    st.stop()
