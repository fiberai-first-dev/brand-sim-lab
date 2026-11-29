"""Audience mode, nav, and shared UI helpers for the Lab webapp."""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path

import streamlit as st

WEBAPP = Path(__file__).resolve().parent
LAB = WEBAPP.parent
REPO = LAB.parent
for p in (REPO, LAB, WEBAPP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from labels import GLOSSARY, glossary_help, glossary_label  # noqa: E402

# Four pages per docs/LAB_V2_PROPOSAL.md "Keeping it simple"
NAV = [
    {"label": "New experiment", "path": "pages/1_New_experiment.py", "host_only": False},
    {"label": "Experiments", "path": "pages/2_Experiments.py", "host_only": False},
    {"label": "Library", "path": "pages/3_Library.py", "host_only": False},
    {"label": "Changes", "path": "pages/4_Changes.py", "host_only": False},
]

HIDE_DEFAULT_NAV_CSS = """
<style>
  [data-testid="stSidebarNav"] { display: none !important; }
  section[data-testid="stSidebar"] > div:first-child { padding-top: 0.5rem; }
</style>
"""


def _query_mode() -> str | None:
    try:
        params = st.query_params
        mode = params.get("mode")
        if isinstance(mode, list):
            mode = mode[0] if mode else None
        return mode
    except Exception:  # noqa: BLE001
        return None


def init_view_mode() -> str:
    """Ensure session view_mode; honour ?mode=host|teammate."""
    q = (_query_mode() or "").lower()
    if q in ("host", "teammate"):
        st.session_state["view_mode"] = q
    if "view_mode" not in st.session_state:
        st.session_state["view_mode"] = "teammate"
    return st.session_state["view_mode"]


def is_host() -> bool:
    init_view_mode()
    return st.session_state.get("view_mode") == "host"


@contextmanager
def host_only():
    if is_host():
        yield True
    else:
        yield False


def technical_detail(label: str = "Show technical detail"):
    """Collapsed expander visible in both modes (content caller may still gate)."""
    return st.expander(label, expanded=False)


def glossary_tip(term: str) -> tuple[str, str]:
    """Returns (plain label, help text) for use with help=."""
    return glossary_label(term), glossary_help(term)


def render_mode_toggle() -> None:
    init_view_mode()
    pin = os.getenv("LAB_HOST_PIN", "").strip()
    options = ["Teammate", "Host"]
    current = "Host" if is_host() else "Teammate"
    choice = st.sidebar.radio(
        "View as",
        options,
        index=options.index(current),
        horizontal=True,
        key="view_as_radio",
    )
    if choice == "Host":
        if pin:
            entered = st.sidebar.text_input("Host PIN", type="password", key="host_pin")
            if entered == pin:
                st.session_state["view_mode"] = "host"
            else:
                st.session_state["view_mode"] = "teammate"
                if entered:
                    st.sidebar.caption("Wrong PIN — staying in Teammate view.")
        else:
            st.session_state["view_mode"] = "host"
    else:
        st.session_state["view_mode"] = "teammate"


def render_nav() -> None:
    """Custom sidebar nav; hides Streamlit's default multipage list."""
    st.markdown(HIDE_DEFAULT_NAV_CSS, unsafe_allow_html=True)
    render_mode_toggle()
    st.sidebar.markdown("---")
    st.sidebar.caption("Navigate")
    host = is_host()
    for item in NAV:
        if item["host_only"] and not host:
            continue
        st.sidebar.page_link(item["path"], label=item["label"])
    st.sidebar.markdown("---")
    try:
        from lab.core.changes import open_count

        n = open_count()
        if n:
            st.sidebar.info(f"{n} open change request{'s' if n != 1 else ''}")
    except Exception:  # noqa: BLE001
        pass


def page_setup(title: str, subtitle: str | None = None) -> None:
    """Call after set_page_config. Renders nav + H1 + one-line purpose."""
    render_nav()
    st.title(title)
    if subtitle:
        st.caption(subtitle)


def synthetic_caveat() -> None:
    st.caption(
        "All brands and conversations are synthetic. Treat results as signals, not market proof."
    )


def glossary_expander() -> None:
    with st.expander("Glossary", expanded=False):
        for term, (label, tip) in GLOSSARY.items():
            st.markdown(f"**{label}** — {tip}")
            if is_host():
                st.caption(f"Internal: {term}")
