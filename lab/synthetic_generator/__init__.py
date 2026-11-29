"""Shim — real implementation lives in ``lab.packs.fill_rate.synthetic_generator``."""
from __future__ import annotations

import sys
from pathlib import Path

# lab/synthetic_generator → repo root (works when cwd is lab/ or repo root)
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from lab.packs.fill_rate.synthetic_generator import generate_brand_dataset  # noqa: E402

__all__ = ["generate_brand_dataset"]
