"""Ops Idea Lab — entrypoint with st.navigation."""
from __future__ import annotations

from pathlib import Path

import streamlit as st

WEBAPP = Path(__file__).resolve().parent

st.set_page_config(
    page_title="Ops Idea Lab",
    page_icon=":material/science:",
    layout="wide",
)

views = WEBAPP / "views"

tests = st.Page(str(views / "tests.py"), title="Tests", icon=":material/science:", default=True)
new_test = st.Page(str(views / "new_test.py"), title="New test", icon=":material/add_circle:")
brands = st.Page(str(views / "brands.py"), title="Brands", icon=":material/storefront:")
admin = st.Page(str(views / "admin.py"), title="Admin", icon=":material/settings:")

nav = st.navigation(
    {
        "Lab": [tests, new_test, brands],
        "Host": [admin],
    }
)
nav.run()
