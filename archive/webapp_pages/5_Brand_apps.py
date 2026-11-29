from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

WEBAPP = Path(__file__).resolve().parents[1]
LAB = WEBAPP.parent
REPO = LAB.parent
APPS = REPO / "apps"
for p in (LAB, WEBAPP, APPS, REPO / "packages"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from brand_hub import render_brand_hub  # noqa: E402
from ui_common import page_setup  # noqa: E402

st.set_page_config(page_title="Brand apps · FyBud Lab", layout="wide")
page_setup(
    "Brand apps",
    "Open the fill-rate / action-card UI the brands saw — switch brand in the sidebar.",
)
render_brand_hub(configure_page=False, show_title=False)
