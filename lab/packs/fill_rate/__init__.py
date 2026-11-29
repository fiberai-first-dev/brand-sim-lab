"""Fill-rate / OTIF problem pack."""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any

from lab.core.library import BrandEntry, FactSheet, ProblemSpec
from lab.packs.fill_rate.synthetic_generator import generate_brand_dataset
from lab.profile_schema import (
    FAMILY_EXCEPTIONS,
    OperatingProfile,
    default_fill_for_channel,
)

PACK_DIR = Path(__file__).resolve().parent
HASH_FILENAME = ".fact_sheet_hash"


def default_demo_app() -> Path:
    return PACK_DIR / "default_app.py"


def fact_sheet_content_hash(fact_sheet: FactSheet) -> str:
    """Stable hash of locked operating slots — regenerate data when this changes."""
    payload = {
        "brand_id": fact_sheet.brand_id,
        "slots": fact_sheet.slots,
        "locked_slots": sorted(fact_sheet.locked_slots or []),
    }
    raw = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _slot(fact_sheet: FactSheet, name: str, default: Any = None) -> Any:
    val = (fact_sheet.slots or {}).get(name, default)
    if val is None or val == "" or val == []:
        return default
    return val


def profile_from_fact_sheet(
    brand: BrandEntry,
    fact_sheet: FactSheet,
    problem: ProblemSpec,
) -> OperatingProfile:
    """Build a generator profile from the locked fact sheet + brand identity.

    Channel / SKU / warehouse / lead-time values come from the fact sheet —
    never from brands.json seed rows.
    """
    identity = brand.identity
    persona = brand.persona
    channels = list(_slot(fact_sheet, "channels") or [])
    if not channels:
        raise ValueError(
            f"Fact sheet for {brand.id} has no channels — cannot generate pack data"
        )
    sku_count = int(_slot(fact_sheet, "sku_count") or 36)
    warehouses = int(_slot(fact_sheet, "warehouses") or 1)
    lead_time = int(_slot(fact_sheet, "lead_time_days") or 5)
    replenishment = int(_slot(fact_sheet, "replenishment_cycle_days") or 7)
    volatility = float(_slot(fact_sheet, "demand_volatility") or 0.25)
    primary_pain = str(
        _slot(fact_sheet, "primary_pain") or "fill rate and on-time delivery"
    )
    # Prefer an explicit family if the problem maps one; else a stable default.
    family = "stock availability"
    if problem.family_to_feature:
        family = next(iter(problem.family_to_feature.keys()))

    return OperatingProfile(
        brand_id=identity.id,
        brand_name=identity.name,
        fictional=identity.fictional,
        region=identity.region,
        country=identity.country,
        currency=identity.currency,
        industry=identity.industry,
        customer_maturity=persona.customer_maturity,
        arr_local=float(identity.arr_local),
        arr_band_label=identity.arr_band_label,
        channels=channels,
        channel_fills=[default_fill_for_channel(c, family) for c in channels],
        sku_count=sku_count,
        warehouse_count=warehouses,
        observation_months=6,
        lead_time_days=lead_time,
        replenishment_cycle_days=replenishment,
        demand_volatility=volatility,
        primary_pain=primary_pain,
        seeded_problem_family=family,
        constraint=persona.constraint,
        hidden_tradeoff=persona.hidden_tradeoff,
        exception_types_claimed=FAMILY_EXCEPTIONS.get(
            family, ["stock_shortfall", "allocation_gap"]
        ),
        data_tier="B",
        source="live-interview",
    )


def generate_data(
    brand: BrandEntry,
    fact_sheet: FactSheet,
    problem: ProblemSpec,
    out_dir: Path,
) -> Path:
    """Write brand CSVs under ``out_dir``; skip rebuild when the fact-sheet hash matches."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    digest = fact_sheet_content_hash(fact_sheet)
    marker = out_dir / HASH_FILENAME
    overview = out_dir / "RCA_Channel_Overview.csv"
    if (
        marker.is_file()
        and marker.read_text(encoding="utf-8").strip() == digest
        and overview.is_file()
        and overview.stat().st_size > 0
    ):
        return out_dir

    profile = profile_from_fact_sheet(brand, fact_sheet, problem)
    generate_brand_dataset(profile, out_dir=out_dir)
    marker.write_text(digest, encoding="utf-8")
    return out_dir


def fingerprint(data_dir: Path) -> str:
    """Short per-channel accepted / on-time fill summary for prompts."""
    overview_path = Path(data_dir) / "RCA_Channel_Overview.csv"
    if not overview_path.is_file() or overview_path.stat().st_size == 0:
        return ""
    with overview_path.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return ""
    return "; ".join(
        f"{r['channel']}: accepted {r['accepted_fill_pct']}% / "
        f"on-time {r['on_time_unit_fill_pct']}%"
        for r in rows
        if r.get("channel")
    )


__all__ = [
    "PACK_DIR",
    "default_demo_app",
    "fact_sheet_content_hash",
    "fingerprint",
    "generate_data",
    "profile_from_fact_sheet",
]
