"""Cached loaders so page switches stay snappy."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st


@st.cache_resource(show_spinner=False)
def cached_library():
    from experiment_io import load_library_safe

    return load_library_safe()


@st.cache_data(ttl=20, show_spinner=False)
def cached_run_cards() -> list[dict[str, Any]]:
    """Lightweight index for the Tests list (no transcripts)."""
    from experiment_io import list_runs, one_line_result_fast

    cards: list[dict[str, Any]] = []
    for r in list_runs():
        cards.append(
            {
                "run_id": r["run_id"],
                "experiment_id": r["experiment_id"],
                "run_dir": str(r["run_dir"]),
                "state": r.get("state") or "unknown",
                "created_utc": r.get("created_utc") or "",
                "brand_count": len(r.get("brand_ids") or []),
                "mode": r.get("mode"),
                "display_name": r.get("display_name") or r["run_id"],
                "is_practice": bool(r.get("is_practice")),
                "summary": one_line_result_fast(Path(r["run_dir"])),
            }
        )
    return cards


def clear_run_cache() -> None:
    cached_run_cards.clear()
