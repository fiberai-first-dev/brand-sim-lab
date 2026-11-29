"""Brands catalog — never empty by default."""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

WEBAPP = Path(__file__).resolve().parents[1]
LAB = WEBAPP.parent
for p in (LAB, WEBAPP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from run_experiment import load_brands  # noqa: E402
from ui_common import page_setup  # noqa: E402

st.set_page_config(page_title="Brands · FyBud Lab", layout="wide")
page_setup("Brands", "The fictional D2C brands in this lab — who they are and what hurts.")

with st.spinner("Loading brands…"):
    brands = load_brands()

if not brands:
    st.warning("No brands in the catalog yet.")
    st.stop()

families = ["All"] + sorted(
    {b.get("seeded_problem_family", "") for b in brands if b.get("seeded_problem_family")}
)
countries = ["All"] + sorted({b.get("country", "") for b in brands if b.get("country")})
c1, c2, c3 = st.columns(3)
with c1:
    family_f = st.selectbox("Problem family", families, index=0)
with c2:
    country_f = st.selectbox("Country", countries, index=0)
with c3:
    search = st.text_input("Search", placeholder="Name or id")

rows = []
for b in brands:
    if family_f != "All" and b.get("seeded_problem_family") != family_f:
        continue
    if country_f != "All" and b.get("country") != country_f:
        continue
    if search.strip():
        q = search.strip().lower()
        blob = f"{b.get('id', '')} {b.get('name', '')} {b.get('primary_pain', '')}".lower()
        if q not in blob:
            continue
    rows.append(
        {
            "ID": b["id"],
            "Name": b["name"],
            "Country": b.get("country"),
            "Industry": b.get("industry"),
            "Problem": b.get("seeded_problem_family"),
            "Primary pain": b.get("primary_pain"),
            "Channels": ", ".join(b.get("channels") or []),
        }
    )

if not rows:
    st.warning("No brands match these filters")
    if st.button("Clear filters"):
        st.rerun()
else:
    st.dataframe(rows, use_container_width=True, hide_index=True)
    st.caption(f"Showing {len(rows)} of {len(brands)} brands")
