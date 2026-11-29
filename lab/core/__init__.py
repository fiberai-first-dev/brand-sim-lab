"""Lab core — shared loaders, schemas, and session engine."""
from __future__ import annotations

from typing import Any

from .library import (
    FactSheet,
    Library,
    LibraryError,
    load_library,
)

# session is imported lazily — avoids circular import when packs load library
# while session is still importing get_pack from lab.packs.


def __getattr__(name: str) -> Any:
    if name in {"ExperimentConfig", "SessionError", "run_experiment"}:
        from . import session as _session

        return getattr(_session, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "ExperimentConfig",
    "FactSheet",
    "Library",
    "LibraryError",
    "SessionError",
    "load_library",
    "run_experiment",
]
