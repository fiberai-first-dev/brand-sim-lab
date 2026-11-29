"""Jobs — Host-facing raw job monitor."""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

WEBAPP = Path(__file__).resolve().parents[1]
LAB = WEBAPP.parent
for p in (LAB, WEBAPP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from console_panels import render_jobs  # noqa: E402
from ui_common import is_host, page_setup  # noqa: E402

st.set_page_config(page_title="Jobs · FyBud Lab", layout="wide")
page_setup("Jobs", "Background test processes and raw logs (Host).")

if not is_host():
    st.info("Jobs are available in Host view. Switch **View as → Host** in the sidebar, or use **My runs** on Run a test.")
    st.page_link("pages/3_Run_a_test.py", label="Go to Run a test")
    st.stop()

render_jobs()
