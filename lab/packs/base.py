"""Problem-pack interface — one pack per problem family that needs synthetic data."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from lab.core.library import BrandEntry, FactSheet, ProblemSpec


@runtime_checkable
class ProblemPack(Protocol):
    """Contract every problem pack must satisfy."""

    def generate_data(
        self,
        brand: BrandEntry,
        fact_sheet: FactSheet,
        problem: ProblemSpec,
        out_dir: Path,
    ) -> Path:
        """Build (or reuse) brand data under ``out_dir``. Return the data directory."""
        ...

    def fingerprint(self, data_dir: Path) -> str:
        """Short KPI summary suitable for injection into brand/FyBud prompts."""
        ...

    def default_demo_app(self) -> Path:
        """Path to the pack's default Streamlit (or similar) demo app."""
        ...
