"""Deprecated entrypoint — use the Lab webapp instead.

  .\\serve_webapp.ps1
  # or
  streamlit run webapp/Home.py
"""
from __future__ import annotations

import streamlit as st

from console_panels import (
    render_brands_catalog,
    render_capability_requests,
    render_hosting_help,
    render_jobs,
    render_run_experiment,
    render_setup,
)

st.set_page_config(page_title="FyBud Lab Console", layout="wide")
st.title("FyBud Lab Console")
st.info(
    "Prefer the multi-page **webapp** for team hosting: "
    "`streamlit run webapp/Home.py` or `.\\serve_webapp.ps1` "
    "(binds `0.0.0.0:8501` for LAN access)."
)

tab_setup, tab_run, tab_jobs, tab_brands, tab_caps, tab_host = st.tabs(
    ["Setup", "Run experiment", "Jobs", "Brands", "Capability requests", "Hosting"]
)
with tab_setup:
    render_setup()
with tab_run:
    render_run_experiment()
with tab_jobs:
    render_jobs()
with tab_brands:
    render_brands_catalog()
with tab_caps:
    render_capability_requests()
with tab_host:
    render_hosting_help()
