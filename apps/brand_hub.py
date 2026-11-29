"""Shim — demo hub lives at ``lab.packs.fill_rate.default_app``."""
from __future__ import annotations

import sys
from pathlib import Path

# apps/brand_hub.py → repo root (works when cwd is lab/ or repo root)
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from lab.packs.fill_rate.default_app import list_brands, render_brand_hub  # noqa: E402

__all__ = ["list_brands", "render_brand_hub"]

if __name__ == "__main__":
    render_brand_hub(configure_page=True)
