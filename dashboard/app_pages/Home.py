"""Public homepage: shows what the machine does, with real recorded sounds."""
import streamlit as st

import auth
import machine
import theme

theme.public_bar()

with st.container(key="home"):
    words, drawing = st.columns([1, 1.12], gap="large", vertical_alignment="center")
    with words:
        st.html('<div class="eb-hero"><h1>Smarter Waste Sorting Starts with a Sound.</h1>'
                f'<p>{theme.BRAND} uses acoustic intelligence to recognise recyclable materials and '
                'automatically direct waste into the appropriate compartments.</p></div>')
        signed_in = auth.signed_in()
        if st.button("Open dashboard" if signed_in else "Admin Login", type="primary",
                     key="home_go"):
            st.switch_page(auth.DASHBOARD_PAGE if signed_in else auth.LOGIN_PAGE)
        choice = st.segmented_control("Drop an item and watch it get sorted",
                                      [m.title() for m in machine.ITEMS], default="Glass",
                                      required=True, key="home_item")
    with drawing:
        theme.picture(machine.stage(choice.lower()))
        st.html('<p class="eb-note">Illustration. Each sound wave is drawn from a real recording '
                'of that material landing.</p>')

    st.html("""
<section class="eb-section">
  <h2>How it works</h2>
  <ol class="eb-steps">
    <li><h3>Drop</h3><p>An item lands on two clear boards at the top of the machine.</p></li>
    <li><h3>Listen</h3><p>A microphone beside the boards records the sound of the impact.</p></li>
    <li><h3>Identify</h3><p>An AI model compares the sound with materials it has learned.</p></li>
    <li><h3>Sort</h3><p>A chute turns to the right bin, the boards open and the item drops in.</p></li>
  </ol>
</section>""")

    about = {
        "glass": "Bottles and jars.",
        "metal": "Cans, caps and clips.",
        "plastic": "Bottles and containers.",
        "paper": "Cardboard and folded paper.",
    }
    materials = "".join(f'<li>{machine.wave_svg(m)}<h3>{m.title()}</h3><p>{text}</p></li>'
                        for m, text in about.items())
    theme.picture(
        '<section class="eb-section"><h2>Every material has its own sound</h2>'
        f'<ul class="eb-materials">{materials}<li><svg class="eb-wave reject" viewBox="0 0 240 56" '
        'aria-hidden="true"><path d="M0 28H240" stroke-dasharray="2 7"/></svg><h3>Reject</h3>'
        '<p>When the model is not sure enough, the item is set aside for a person to check.</p></li>'
        '</ul></section>')

    st.html("""
<section class="eb-section eb-does">
  <h2>What the system does</h2>
  <dl>
    <div><dt>Recognises materials by sound</dt><dd>No camera. One microphone listens for glass, metal, plastic and paper.</dd></div>
    <div><dt>Sorts by itself</dt><dd>Two boards and a swing chute send each item to one of five bins.</dd></div>
    <div><dt>Watches the bins</dt><dd>A distance sensor for each bin estimates how full it is.</dd></div>
    <div><dt>Keeps the team informed</dt><dd>A dashboard for administrators, and an alert when a bin reaches 80%.</dd></div>
  </dl>
</section>""")
    theme.picture(
        f'<footer class="eb-foot"><div><div class="eb-brand">{theme.mark()}<span>{theme.BRAND}</span>'
        '</div><p>A smart recycling bin for condo residents that sorts waste by the sound it makes.'
        '</p></div><p>A hackathon prototype. An ESP32-S3 controls the microphone, motors and bin '
        'sensors, and the sound model runs on a laptop.</p></footer>')
