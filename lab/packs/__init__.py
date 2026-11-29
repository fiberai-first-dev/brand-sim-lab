"""Problem packs — synthetic data + demo apps behind a shared interface."""
from __future__ import annotations

from typing import TYPE_CHECKING

from lab.packs.base import ProblemPack

if TYPE_CHECKING:
    pass

# Lazy registry — importing fill_rate at module level pulls lab.core.library and
# can circular-import through lab.core → session → get_pack while packs is loading.
_PACK_REGISTRY: dict[str, ProblemPack] | None = None


def _registry() -> dict[str, ProblemPack]:
    global _PACK_REGISTRY
    if _PACK_REGISTRY is None:
        from lab.packs import fill_rate as fill_rate_pack

        _PACK_REGISTRY = {"fill_rate": fill_rate_pack}
    return _PACK_REGISTRY


def get_pack(name: str | None) -> ProblemPack | None:
    """Return the pack module for ``name``, or None when the problem is talk-only."""
    if name is None or str(name).strip() == "" or str(name).strip().lower() == "null":
        return None
    key = str(name).strip()
    reg = _registry()
    if key not in reg:
        known = ", ".join(sorted(reg)) or "(none)"
        raise KeyError(f"Unknown problem pack {key!r}. Known packs: {known}")
    return reg[key]


def __getattr__(name: str):
    if name == "PACK_REGISTRY":
        return _registry()
    if name == "fill_rate_pack":
        return _registry()["fill_rate"]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["ProblemPack", "PACK_REGISTRY", "get_pack", "fill_rate_pack"]
