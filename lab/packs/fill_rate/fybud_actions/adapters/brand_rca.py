"""Adapter: brand synthetic RCA CSVs → normalized exception records."""
from __future__ import annotations

from pathlib import Path

import pandas as pd


CAUSE_TO_FAMILY_HINT = {
    "insufficient_warehouse_stock": "stock availability",
    "warehouse_picking_failure": "picking",
    "supplier_delay": "supplier delays",
    "appointment_miss": "appointments",
    "commercial_block": "master-data validation",
    "allocation": "allocation",
}


def _missing_qty_fields() -> list[str]:
    return [
        f
        for f, v in {
            "available_stock_units": None,
            "unit_price": None,
            "lead_time_days": None,
        }.items()
        if v is None
    ]


def _confidence(label: object) -> float:
    return {"high": 0.85, "medium": 0.7, "low": 0.45}.get(
        str(label or "medium").lower(), 0.6
    )


def load_exceptions(data_dir: Path, brand_id: str, family: str, limit: int = 5) -> list[dict]:
    data_dir = Path(data_dir)
    causes_path = data_dir / "RCA_Trade_Causes.csv"
    lines_path = data_dir / "Trade_PO_Lines.csv"
    consumer_causes_path = data_dir / "RCA_Consumer_Causes.csv"
    consumer_lines_path = data_dir / "Customer_Lines.csv"
    exceptions_path = data_dir / "RCA_Trade_Service_Exceptions.csv"
    overview_path = data_dir / "RCA_Channel_Overview.csv"

    rows: list[dict] = []
    if causes_path.exists() and causes_path.stat().st_size:
        causes = pd.read_csv(causes_path)
        lines = pd.read_csv(lines_path) if lines_path.exists() else pd.DataFrame()
        line_map = {}
        if not lines.empty and "po_line_id" in lines.columns:
            line_map = lines.set_index("po_line_id").to_dict(orient="index")
        for _, r in causes.head(limit * 2).iterrows():
            line = line_map.get(r.get("po_line_id"), {})
            ordered = float(line.get("requested_qty") or r.get("affected_units") or 0)
            fulfilled = float(line.get("accepted_qty") or max(0, ordered - float(r.get("affected_units") or 0)))
            cause = str(r.get("root_cause") or r.get("failure_stage") or "unknown")
            rows.append(
                {
                    "brand_id": brand_id,
                    "flag_id": str(r.get("cause_id") or f"{brand_id}-flag"),
                    "source_record_refs": [str(r.get("po_id") or ""), str(r.get("po_line_id") or "")],
                    "sku": str(line.get("sku_id") or "unknown_sku"),
                    "channel": str(line.get("channel") or "unknown_channel"),
                    "issue_type": family or CAUSE_TO_FAMILY_HINT.get(cause, "stock availability"),
                    "cause_candidates": [
                        {
                            "code": cause,
                            "confidence": _confidence(r.get("confidence")),
                            "evidence_refs": [str(r.get("po_id") or "")],
                        }
                    ],
                    "ordered_qty": ordered,
                    "fulfilled_qty": fulfilled,
                    "lead_time_days": None,
                    "available_stock_units": None,
                    "unit_price": None,
                    "currency": None,
                    "missing_fields": _missing_qty_fields(),
                    "data_source": "brand_rca_trade_causes",
                    "confidence_label": str(r.get("confidence") or "medium"),
                }
            )
    elif consumer_causes_path.exists() and consumer_causes_path.stat().st_size:
        causes = pd.read_csv(consumer_causes_path)
        lines = (
            pd.read_csv(consumer_lines_path)
            if consumer_lines_path.exists() and consumer_lines_path.stat().st_size
            else pd.DataFrame()
        )
        line_map = {}
        if not lines.empty and "order_line_id" in lines.columns:
            line_map = lines.set_index("order_line_id").to_dict(orient="index")
        for _, r in causes.head(limit * 2).iterrows():
            line = line_map.get(r.get("order_line_id"), {})
            ordered = float(line.get("requested_qty") or r.get("affected_units") or 0)
            fulfilled = float(
                line.get("accepted_qty")
                if line.get("accepted_qty") is not None
                else max(0, ordered - float(r.get("affected_units") or 0))
            )
            cause = str(r.get("root_cause") or r.get("failure_stage") or "unknown")
            rows.append(
                {
                    "brand_id": brand_id,
                    "flag_id": str(r.get("cause_id") or f"{brand_id}-cc-flag"),
                    "source_record_refs": [
                        str(r.get("order_id") or ""),
                        str(r.get("order_line_id") or ""),
                    ],
                    "sku": str(r.get("sku_id") or line.get("sku_id") or "unknown_sku"),
                    "channel": str(r.get("channel") or line.get("channel") or "unknown_channel"),
                    "issue_type": family or CAUSE_TO_FAMILY_HINT.get(cause, "stock availability"),
                    "cause_candidates": [
                        {
                            "code": cause,
                            "confidence": _confidence(r.get("confidence")),
                            "evidence_refs": [str(r.get("order_id") or "")],
                        }
                    ],
                    "ordered_qty": ordered,
                    "fulfilled_qty": fulfilled,
                    "lead_time_days": None,
                    "available_stock_units": None,
                    "unit_price": None,
                    "currency": None,
                    "missing_fields": _missing_qty_fields(),
                    "data_source": "brand_rca_consumer_causes",
                    "confidence_label": str(r.get("confidence") or "medium"),
                }
            )
    elif exceptions_path.exists() and exceptions_path.stat().st_size:
        ex = pd.read_csv(exceptions_path).head(limit)
        for i, r in ex.iterrows():
            rows.append(
                {
                    "brand_id": brand_id,
                    "flag_id": f"{brand_id}-ex-{i}",
                    "source_record_refs": [str(r.get("po_id") or "")],
                    "sku": "unknown_sku",
                    "channel": str(r.get("channel") or "unknown"),
                    "issue_type": family,
                    "cause_candidates": [
                        {
                            "code": str(r.get("exception_type") or "unknown"),
                            "confidence": 0.55,
                            "evidence_refs": [str(r.get("po_id") or "")],
                        }
                    ],
                    "ordered_qty": None,
                    "fulfilled_qty": None,
                    "missing_fields": ["ordered_qty", "fulfilled_qty", "sku", "available_stock_units"],
                    "data_source": "brand_rca_service_exceptions",
                    "confidence_label": "low",
                }
            )

    # Always attach a channel-level insufficient-evidence style case if needed
    if overview_path.exists() and overview_path.stat().st_size and len(rows) < 2:
        ov = pd.read_csv(overview_path).iloc[0]
        rows.append(
            {
                "brand_id": brand_id,
                "flag_id": f"{brand_id}-channel-risk",
                "source_record_refs": [f"channel:{ov.get('channel')}"],
                "sku": "top_sku_unknown",
                "channel": str(ov.get("channel")),
                "issue_type": family,
                "cause_candidates": [{"code": "unknown", "confidence": 0.3, "evidence_refs": []}],
                "ordered_qty": float(ov.get("requested_units") or 0),
                "fulfilled_qty": float(ov.get("requested_units") or 0)
                * float(ov.get("accepted_fill_pct") or 0)
                / 100.0,
                "missing_fields": ["sku", "available_stock_units", "unit_price", "root_cause"],
                "data_source": "channel_overview_aggregate",
                "confidence_label": "low",
            }
        )
    return rows[:limit]
