"""Shim — real implementation lives in ``lab.packs.fill_rate.fybud_actions``."""
from __future__ import annotations

import sys
from pathlib import Path

# packages/fybud_actions → repo root (works when cwd is lab/ or repo root)
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from lab.packs.fill_rate.fybud_actions import (  # noqa: E402
    build_brand_recommendations,
    render_recommendation_cards,
)

__all__ = [
    "build_brand_recommendations",
    "render_recommendation_cards",
]
