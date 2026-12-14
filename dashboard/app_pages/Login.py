"""Admin sign-in page."""
import html

import streamlit as st

import auth
import theme

if auth.signed_in():
    st.switch_page(auth.DASHBOARD_PAGE)

theme.public_bar()
with st.container(key="login"):
    with st.container(key="card_login"):
        theme.picture(f'<div class="eb-login">{theme.mark()}</div>')
        st.html(f'<div class="eb-login"><h1>Sign in to {theme.BRAND}</h1>'
                '<p>Sorting results, bin levels and alerts for administrators.</p></div>')
        with st.form("login"):
            entered = st.text_input("Admin password", type="password",
                                    placeholder="Enter your password")
            go = st.form_submit_button("Sign in", type="primary", width="stretch")
        if go:
            if auth.try_sign_in(entered):
                st.switch_page(st.session_state.pop("after_login", auth.DASHBOARD_PAGE))
            st.error("That password is not correct. Please try again.",
                     icon=":material/error:")
        hint = auth.default_password_hint()
        note = (f"Demo password: <b>{html.escape(hint)}</b>" if hint
                else f"For the {theme.BRAND} team only.")
        st.html(f'<div class="eb-login-note">{note}</div>')
    with st.container(key="login_back"):
        if st.button("Back to homepage", key="login_home", icon=":material/arrow_back:"):
            st.switch_page(auth.HOME_PAGE)
