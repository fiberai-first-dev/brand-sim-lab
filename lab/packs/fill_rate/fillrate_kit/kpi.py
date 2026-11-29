from __future__ import annotations

from pathlib import Path

import pandas as pd


def load_channel_overview(data_dir: str | Path) -> pd.DataFrame:
    path = Path(data_dir) / "RCA_Channel_Overview.csv"
    if not path.exists() or path.stat().st_size == 0:
        return pd.DataFrame()
    return pd.read_csv(path)


def summarize_fill_vs_otif(df: pd.DataFrame) -> dict:
    if df.empty:
        return {}
    return {
        "channels": int(len(df)),
        "avg_accepted_fill_pct": float(df["accepted_fill_pct"].mean()),
        "avg_on_time_unit_fill_pct": float(df["on_time_unit_fill_pct"].mean()),
        "note": "on_time_unit_fill is unit-based, not document-level OTIF",
    }
