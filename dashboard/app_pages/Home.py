"""Public homepage: the first thing every visitor sees."""
import streamlit as st

import auth
import theme

theme.public_bar()
with st.container(key="home"):
    st.html('<div class="eb-home"><h1>Smarter Waste Sorting Starts with a Sound.</h1>'
            f'<p>{theme.BRAND} listens to the sound an item makes when it lands, recognises the '
            'material and moves it into the right compartment by itself.</p></div>')
    signed_in = auth.signed_in()
    if st.button("Open dashboard" if signed_in else "Admin Login", type="primary",
                 key="home_go"):
        st.switch_page(auth.DASHBOARD_PAGE if signed_in else auth.LOGIN_PAGE)
    theme.picture(theme.sound_to_bins())
    st.html(f'<div class="eb-foot">{theme.BRAND} · Intelligent waste segregation by acoustic '
            'recognition</div>')
