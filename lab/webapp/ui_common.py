"""Shared UI helpers for the Ops Idea Lab webapp."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import streamlit as st

WEBAPP = Path(__file__).resolve().parent
LAB = WEBAPP.parent
REPO = LAB.parent
for p in (REPO, LAB, WEBAPP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from labels import GLOSSARY, glossary_help, glossary_label  # noqa: E402

SYNTHETIC_CAVEAT = (
    "All brands and conversations are synthetic. Treat results as signals, not market proof."
)


def ensure_paths() -> None:
    for p in (REPO, LAB, WEBAPP):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))


def host_pin_configured() -> bool:
    return bool(os.getenv("LAB_HOST_PIN", "").strip())


def is_host() -> bool:
    """True when Admin has been unlocked this session (or no PIN is set)."""
    pin = os.getenv("LAB_HOST_PIN", "").strip()
    if not pin:
        return True
    return bool(st.session_state.get("admin_unlocked"))


def require_admin() -> bool:
    """Gate Admin page content. Returns True when the user may proceed."""
    pin = os.getenv("LAB_HOST_PIN", "").strip()
    if not pin:
        st.session_state["admin_unlocked"] = True
        return True
    if st.session_state.get("admin_unlocked"):
        if st.button("Lock Admin", key="admin_lock"):
            st.session_state["admin_unlocked"] = False
            st.rerun()
        return True
    st.subheader("Admin")
    st.caption("Enter the host PIN to open Admin.")
    entered = st.text_input("Host PIN", type="password", key="admin_pin_input")
    if st.button("Unlock", type="primary", key="admin_unlock"):
        if entered == pin:
            st.session_state["admin_unlocked"] = True
            st.rerun()
        st.error("Wrong PIN.")
    return False


def page_header(title: str, subtitle: str | None = None) -> None:
    st.title(title)
    if subtitle:
        st.caption(subtitle)


def synthetic_caveat() -> None:
    """Show once — only call from the test results view."""
    st.caption(SYNTHETIC_CAVEAT)


def glossary_tip(term: str) -> tuple[str, str]:
    return glossary_label(term), glossary_help(term)


def glossary_expander() -> None:
    with st.expander("Glossary", expanded=False):
        for _term, (label, tip) in GLOSSARY.items():
            st.markdown(f"**{label}** — {tip}")


def technical_detail(label: str = "Show technical detail"):
    return st.expander(label, expanded=False)
