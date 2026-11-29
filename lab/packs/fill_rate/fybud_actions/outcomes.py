"""M5 — Observational outcome measurement (no ticket closure)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd


def observational_outcome(data_dir: Path, recommendation: dict) -> dict:
    """Compare channel overview snapshot fields when available; never claim causality."""
    data_dir = Path(data_dir)
    overview = data_dir / "RCA_Channel_Overview.csv"
    channel = (recommendation.get("channel") or "").strip()
    if not overview.exists() or not overview.stat().st_size:
        return {
            "status": "not_measurable",
            "reason": "No RCA_Channel_Overview.csv for follow-up observation",
            "required": ["later_channel_snapshot"],
        }
    df = pd.read_csv(overview)
    row = None
    if channel and "channel" in df.columns:
        hit = df[df["channel"].astype(str) == channel]
        if not hit.empty:
            row = hit.iloc[0]
    if row is None and not df.empty:
        row = df.iloc[0]
        channel = str(row.get("channel"))
    accepted = float(row.get("accepted_fill_pct") or 0)
    on_time = float(row.get("on_time_unit_fill_pct") or 0)
    return {
        "status": "baseline_only",
        "limitation": (
            "Only a single synthetic snapshot exists; no later follow-up window. "
            "This is a measurement plan, not observed uplift from FyBud."
        ),
        "process_observation": {
            "status": "not_measurable",
            "note": "No second snapshot to detect ETA/allocation/master-data change",
        },
        "service_observation": {
            "status": "baseline_captured",
            "channel": channel,
            "accepted_fill_pct": accepted,
            "on_time_unit_fill_pct": on_time,
            "baseline_window": "synthetic_dataset_current",
            "followup_window": "not_available",
        },
        "economic_observation": {
            "status": "not_measurable",
            "reason": "unit_price / margin not present in lite dataset",
        },
        "recommendation_id": recommendation.get("recommendation_id"),
    }
