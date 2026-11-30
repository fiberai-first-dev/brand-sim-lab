"""Brands — reference cards for the fictional panel."""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

WEBAPP = Path(__file__).resolve().parents[1]
LAB = WEBAPP.parent
REPO = LAB.parent
for p in (REPO, LAB, WEBAPP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from cache_helpers import cached_library  # noqa: E402
from experiment_io import load_fact_sheet_plain  # noqa: E402
from labels import slot_label  # noqa: E402
from ui_common import page_header  # noqa: E402

page_header(
    "Brands",
    "Who's on the panel, what we know about them, and how they talk.",
)

library = cached_library()
brands = list(library.roster.brands)

countries = sorted({b.identity.country for b in brands})
industries = sorted({b.identity.industry for b in brands})

c1, c2 = st.columns(2)
sel_country = c1.multiselect("Country", countries, default=[], key="brands_country")
sel_industry = c2.multiselect("Industry", industries, default=[], key="brands_industry")

filtered = brands
if sel_country:
    filtered = [b for b in filtered if b.identity.country in sel_country]
if sel_industry:
    filtered = [b for b in filtered if b.identity.industry in sel_industry]

st.caption(f"{len(filtered)} brands — pick one for detail")

if not filtered:
    st.info("No brands match these filters.")
else:
    options = {b.id: f"{b.identity.name} · {b.identity.country} · {b.identity.industry}" for b in filtered}
    pick = st.selectbox(
        "Brand",
        options=list(options.keys()),
        format_func=lambda i: options.get(i, i),
        key="brands_pick",
    )
    b = next(x for x in filtered if x.id == pick)
    sheet = load_fact_sheet_plain(b.id)
    slots = sheet.get("slots") or {}
    evidence = sheet.get("evidence") or {}
    filled = {k: v for k, v in slots.items() if v not in (None, "", [])}

    with st.container(border=True):
        st.markdown(f"**{b.identity.name}**")
        st.caption(
            f"{b.identity.country} · {b.identity.industry} · {b.identity.arr_band_label}"
        )
        st.markdown("**How they talk**")
        st.write(b.persona.communication_style)
        st.markdown("**What we know**")
        if not filled:
            st.caption("Nothing filled yet.")
        else:
            for k, v in filled.items():
                line = f"{slot_label(k)}: {v}"
                quote = evidence.get(k)
                if quote:
                    st.markdown(f"- {line}  \n  _{quote}_")
                else:
                    st.markdown(f"- {line}")

    with st.expander(f"All {len(filtered)} names"):
        for x in filtered:
            st.write(f"{x.identity.name} · {x.identity.country} · {x.identity.industry}")
