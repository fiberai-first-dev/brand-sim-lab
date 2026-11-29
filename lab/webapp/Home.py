"""Start here — teammate landing page."""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

WEBAPP = Path(__file__).resolve().parent
LAB = WEBAPP.parent
for p in (LAB, WEBAPP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from console_panels import render_hosting_help, render_setup  # noqa: E402
from jobs import api_key_present  # noqa: E402
from labels import run_label, run_label_caption  # noqa: E402
from run_data import would_pilot_count, load_run, pick_default_run  # noqa: E402
from ui_common import (  # noqa: E402
    glossary_expander,
    is_host,
    page_setup,
    synthetic_caveat,
)

st.set_page_config(page_title="Start here · FyBud Lab", layout="wide")
page_setup(
    "Start here",
    "Open the latest verdict, try a quick test, or ask for a feature — no phases or JSON required.",
)

st.markdown(
    "### We pitch a fill-rate / OTIF product to 30 fictional D2C brands. "
    "They react. We learn what they'd actually accept."
)

c1, c2, c3, c4 = st.columns(4)
for col, text in zip(
    (c1, c2, c3, c4),
    ("30 fictional brands", "we pitch", "they react", "we learn"),
):
    col.info(text)

b1, b2, b3 = st.columns(3)
with b1:
    st.page_link("pages/1_Verdict.py", label="See the latest verdict")
with b2:
    if st.button("Try a quick test", type="primary", use_container_width=True):
        st.session_state["preset_override"] = "quick"
        st.switch_page("pages/3_Run_a_test.py")
with b3:
    st.page_link("pages/4_Ask_for_a_feature.py", label="Ask for a new feature to test")

st.divider()
latest = pick_default_run()
if not latest:
    st.info("No results yet. Start with a Quick check.")
    if st.button("Open Run a test"):
        st.session_state["preset_override"] = "quick"
        st.switch_page("pages/3_Run_a_test.py")
else:
    data = load_run(latest)
    cfg = data["config"]
    pass_score = int(cfg.get("pass_score") or 4)
    passed, total = would_pilot_count(data["satisfactions"], pass_score)
    pct = int(round(100 * passed / total)) if total else 0
    st.subheader("Latest run")
    st.markdown(f"**{data['label']}**")
    if is_host():
        st.caption(run_label_caption(latest))
    m1, m2, m3 = st.columns(3)
    m1.metric("Would pilot", f"{passed} of {total}" if total else "Not run in this experiment")
    m2.metric("Share", f"{pct}%" if total else "Not run in this experiment")
    m3.metric("Pilot bar", f"≥ {pass_score}/5", help="Minimum score for 'would pilot'")
    st.page_link("pages/1_Verdict.py", label="Open full verdict")

synthetic_caveat()
glossary_expander()

if is_host():
    st.divider()
    st.subheader("Host · Lab status")
    render_setup()
    st.caption(f"OpenAI key usable: {'yes' if api_key_present() else 'no'}")
    render_hosting_help()
