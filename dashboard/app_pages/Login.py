"""Admin sign-in page."""
import streamlit as st

import auth
import machine
import theme

if auth.signed_in():
    st.switch_page(auth.DASHBOARD_PAGE)

theme.public_bar()
with st.container(key="login"):
    theme.picture(f'<div class="eb-login">{machine.wave_svg("glass", 360, 44)}'
                  f'<h1>Sign in to {theme.BRAND}</h1><p>For administrators of the sorting '
                  'system.</p></div>')
    with st.form("login", border=False):
        entered = st.text_input("Admin password", type="password", autocomplete="current-password")
        go = st.form_submit_button("Sign in", type="primary", width="stretch")
    if go:
        if auth.try_sign_in(entered or ""):
            st.switch_page(st.session_state.pop("after_login", auth.DASHBOARD_PAGE))
        st.error("That password is not correct. Please try again.", icon=":material/error:")
    if st.button("Back to homepage", key="login_home", type="tertiary",
                 icon=":material/arrow_back:"):
        st.switch_page(auth.HOME_PAGE)
