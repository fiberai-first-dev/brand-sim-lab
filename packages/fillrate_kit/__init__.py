"""Shim — real implementation lives in ``lab.packs.fill_rate.fillrate_kit``."""
from __future__ import annotations

import sys
from pathlib import Path

# packages/fillrate_kit → repo root (works when cwd is lab/ or repo root)
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from lab.packs.fill_rate.fillrate_kit import (  # noqa: E402
    load_channel_overview,
    summarize_fill_vs_otif,
)

__all__ = ["load_channel_overview", "summarize_fill_vs_otif"]
