"""Deterministic brand-specific synthetic dataset from OperatingProfile.

CrunchCo Level-2 is the schema/reference only — rows are generated per brand.
Produces Level-2-lite tables suitable for fill-rate / OTIF / stage RCA demos.
"""
from __future__ import annotations

import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

from lab.profile_schema import OperatingProfile

# lab/packs/fill_rate/synthetic_generator/generator.py → repo root
ROOT = Path(__file__).resolve().parents[4]
BRANDS_ROOT = ROOT / "brands"


def _seed(brand_id: str) -> int:
    return 1000 + int(brand_id[1:]) * 97


def _months(n: int, start: date = date(2026, 4, 1)) -> list[date]:
    months = []
    y, m = start.year, start.month
    for _ in range(n):
        months.append(date(y, m, 1))
        m += 1
        if m > 12:
            m = 1
            y += 1
    return months


def _write_csv(path: Path, rows: list[dict], fieldnames: list[str] | None = None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields = fieldnames or list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def _arr_scale(profile: OperatingProfile) -> float:
    # Normalize roughly to "CrunchCo-like" mid India brand ≈ 5 Cr → scale 1.0
    if profile.currency == "INR":
        return max(0.35, min(1.8, profile.arr_local / 5e7))
    if profile.currency == "EUR":
        return max(0.35, min(1.8, profile.arr_local / 1.2e6))
    return max(0.35, min(1.8, profile.arr_local / 1.5e6))


def generate_brand_dataset(profile: OperatingProfile, out_dir: Path | None = None) -> Path:
    out_dir = out_dir or (BRANDS_ROOT / f"{profile.brand_id}_{profile.brand_name}" / "data")
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(_seed(profile.brand_id))
    scale = _arr_scale(profile)
    months = _months(profile.observation_months)

    # --- SKU master ---
    skus = []
    for i in range(1, profile.sku_count + 1):
        skus.append(
            {
                "sku_id": f"{profile.brand_id}-SKU-{i:03d}",
                "sku_name": f"{profile.brand_name} Item {i}",
                "industry": profile.industry,
                "base_units_per_pack": 1 if i % 5 else (4 if i % 10 else 10),
                "active": "Y",
            }
        )
    _write_csv(out_dir / "SKU_Master.csv", skus)

    # --- Locations ---
    locs = [
        {
            "location_id": f"{profile.brand_id}-WH-{w}",
            "location_type": "warehouse",
            "country": profile.country,
            "region": profile.region,
        }
        for w in range(1, profile.warehouse_count + 1)
    ]
    locs.append(
        {
            "location_id": f"{profile.brand_id}-MFG-1",
            "location_type": "contract_manufacturer",
            "country": profile.country,
            "region": profile.region,
        }
    )
    _write_csv(out_dir / "Locations.csv", locs)

    # Demand sizing
    monthly_base_units = int(8000 * scale)
    # Mid-period deterioration (July-like) for RCA drama
    month_fill_mult = []
    for idx, _ in enumerate(months):
        # index 3 ≈ July if starting April
        if idx == 3:
            month_fill_mult.append(0.88)
        elif idx == 4:
            month_fill_mult.append(0.93)
        else:
            month_fill_mult.append(1.0)

    channel_kpis = []
    trade_po_lines = []
    trade_pos = []
    consumer_lines = []
    consumer_orders = []
    causes = []
    po_summaries = []
    service_exceptions = []

    po_seq = 0
    order_seq = 0
    cause_seq = 0

    family = profile.seeded_problem_family

    for ch in profile.channel_fills:
        claim_d = ch.usual_dispatch_fill_pct / 100.0
        claim_a = ch.usual_accepted_fill_pct / 100.0
        claim_o = ch.usual_on_time_unit_fill_pct / 100.0
        is_trade = ch.channel_type in ("quick_commerce_po", "retail_po")

        for mi, month in enumerate(months):
            mult = month_fill_mult[mi]
            # Channel share
            share = 1.0 / max(1, len(profile.channel_fills))
            req = int(monthly_base_units * share * (0.9 + 0.2 * rng.random()))
            # Apply claimed fills with month shock
            dispatch_fill = min(0.995, claim_d * mult)
            accepted_fill = min(dispatch_fill, claim_a * mult)
            on_time_fill = min(accepted_fill, claim_o * (0.95 if mi != 3 else 0.75))

            dispatched = int(req * dispatch_fill)
            accepted = int(req * accepted_fill)
            on_time_accepted = int(req * on_time_fill)
            short = req - accepted

            channel_kpis.append(
                {
                    "brand_id": profile.brand_id,
                    "channel": ch.channel,
                    "channel_type": ch.channel_type,
                    "month": month.isoformat(),
                    "requested_units": req,
                    "dispatched_units": dispatched,
                    "accepted_units": accepted,
                    "on_time_accepted_units": on_time_accepted,
                    "dispatch_fill_pct": round(100 * dispatched / req, 2) if req else 0,
                    "accepted_fill_pct": round(100 * accepted / req, 2) if req else 0,
                    "on_time_unit_fill_pct": round(100 * on_time_accepted / req, 2) if req else 0,
                }
            )

            if is_trade:
                # Split monthly demand into a few POs
                n_pos = max(2, int(4 * scale))
                remaining_req = req
                remaining_acc = accepted
                for p in range(n_pos):
                    po_seq += 1
                    po_id = f"{profile.brand_id}-PO-{po_seq:04d}"
                    if p == n_pos - 1:
                        po_req = remaining_req
                        po_acc = remaining_acc
                    else:
                        po_req = max(1, remaining_req // (n_pos - p))
                        po_acc = min(po_req, max(0, remaining_acc // (n_pos - p)))
                        remaining_req -= po_req
                        remaining_acc -= po_acc

                    # Waterfall losses
                    commercial_block = 0
                    alloc_gap = 0
                    pick_gap = 0
                    recv_reject = 0
                    if family == "master-data validation" and rng.random() < 0.15:
                        commercial_block = int(po_req * 0.08)
                    gap = po_req - po_acc - commercial_block
                    gap = max(0, gap)
                    if family in ("stock availability", "allocation", "supplier delays", "expiry planning", "variant allocation"):
                        alloc_gap = int(gap * 0.75)
                        pick_gap = int(gap * 0.15)
                        recv_reject = gap - alloc_gap - pick_gap
                    elif family == "picking":
                        alloc_gap = int(gap * 0.25)
                        pick_gap = int(gap * 0.65)
                        recv_reject = gap - alloc_gap - pick_gap
                    elif family == "appointments":
                        alloc_gap = int(gap * 0.4)
                        pick_gap = int(gap * 0.1)
                        recv_reject = gap - alloc_gap - pick_gap
                    else:
                        alloc_gap = int(gap * 0.7)
                        pick_gap = max(0, gap - alloc_gap)

                    eligible = po_req - commercial_block
                    allocated = eligible - alloc_gap
                    picked = allocated - pick_gap
                    shipped = picked
                    accepted_u = shipped - recv_reject
                    # Fix rounding
                    if accepted_u != po_acc and commercial_block == 0:
                        # nudge recv
                        recv_reject = shipped - po_acc
                        accepted_u = po_acc

                    sku = rng.choice(skus)
                    line_id = f"{po_id}-L1"
                    wh = rng.choice(locs[: profile.warehouse_count])
                    trade_pos.append(
                        {
                            "po_id": po_id,
                            "brand_id": profile.brand_id,
                            "channel": ch.channel,
                            "po_date": (month + timedelta(days=rng.randint(0, 25))).isoformat(),
                            "promised_date": (month + timedelta(days=rng.randint(3, 28))).isoformat(),
                            "status": "closed",
                            "warehouse_id": wh["location_id"],
                        }
                    )
                    trade_po_lines.append(
                        {
                            "po_line_id": line_id,
                            "po_id": po_id,
                            "sku_id": sku["sku_id"],
                            "channel": ch.channel,
                            "requested_qty": po_req,
                            "commercial_blocked_qty": commercial_block,
                            "eligible_qty": eligible,
                            "allocated_qty": allocated,
                            "picked_qty": picked,
                            "shipped_qty": shipped,
                            "accepted_qty": accepted_u,
                            "dispatch_fill_pct": round(100 * shipped / po_req, 2) if po_req else 0,
                            "accepted_fill_pct": round(100 * accepted_u / po_req, 2) if po_req else 0,
                        }
                    )

                    primary = "insufficient_warehouse_stock"
                    if commercial_block:
                        primary = "commercial_validation_block"
                    elif pick_gap >= alloc_gap and pick_gap > 0:
                        primary = "warehouse_picking_failure"
                    elif recv_reject > alloc_gap and recv_reject > 0:
                        primary = "receiving_damage_or_rejection"
                    elif family == "appointments":
                        primary = "appointment_or_timeliness_issue"
                    elif family == "supplier delays":
                        primary = "supplier_or_production_delay"

                    contrib = []
                    if alloc_gap:
                        causes.append(
                            {
                                "cause_id": f"{profile.brand_id}-C-{cause_seq}",
                                "po_id": po_id,
                                "po_line_id": line_id,
                                "failure_stage": "allocation",
                                "root_cause": "insufficient_warehouse_stock",
                                "affected_units": alloc_gap,
                                "confidence": "medium",
                            }
                        )
                        cause_seq += 1
                        contrib.append("insufficient_warehouse_stock")
                    if pick_gap:
                        causes.append(
                            {
                                "cause_id": f"{profile.brand_id}-C-{cause_seq}",
                                "po_id": po_id,
                                "po_line_id": line_id,
                                "failure_stage": "picking",
                                "root_cause": "warehouse_picking_failure",
                                "affected_units": pick_gap,
                                "confidence": "medium",
                            }
                        )
                        cause_seq += 1
                        contrib.append("warehouse_picking_failure")
                    if commercial_block:
                        causes.append(
                            {
                                "cause_id": f"{profile.brand_id}-C-{cause_seq}",
                                "po_id": po_id,
                                "po_line_id": line_id,
                                "failure_stage": "commercial_validation",
                                "root_cause": "commercial_validation_block",
                                "affected_units": commercial_block,
                                "confidence": "high",
                            }
                        )
                        cause_seq += 1
                    if recv_reject:
                        causes.append(
                            {
                                "cause_id": f"{profile.brand_id}-C-{cause_seq}",
                                "po_id": po_id,
                                "po_line_id": line_id,
                                "failure_stage": "receiving",
                                "root_cause": "receiving_damage_or_rejection",
                                "affected_units": recv_reject,
                                "confidence": "high",
                            }
                        )
                        cause_seq += 1
                        contrib.append("receiving_damage_or_rejection")

                    lost = po_req - accepted_u
                    po_summaries.append(
                        {
                            "po_id": po_id,
                            "channel": ch.channel,
                            "requested_qty": po_req,
                            "accepted_qty": accepted_u,
                            "accepted_fill_pct": round(100 * accepted_u / po_req, 2) if po_req else 0,
                            "units_short": lost,
                            "primary_rca": primary if lost else "supplied",
                            "contributing_rca": "|".join(dict.fromkeys(contrib)) if lost else "",
                        }
                    )

                    if family == "appointments" or on_time_fill < accepted_fill * 0.9:
                        service_exceptions.append(
                            {
                                "po_id": po_id,
                                "channel": ch.channel,
                                "exception_type": "late_vs_promise" if rng.random() < 0.7 else "appointment_miss",
                                "affects_accepted_qty": "N",
                                "month": month.isoformat(),
                            }
                        )
            else:
                # Consumer orders — aggregate lines for lite dataset
                n_orders = max(20, int(120 * scale * share))
                for _ in range(n_orders):
                    order_seq += 1
                    oid = f"{profile.brand_id}-ORD-{order_seq:05d}"
                    sku = rng.choice(skus)
                    q = rng.randint(1, 6) * sku["base_units_per_pack"]
                    # Bernoulli-ish fill using monthly fill
                    shipped_q = q if rng.random() < dispatch_fill else max(0, q - rng.randint(1, max(1, q // 2)))
                    consumer_orders.append(
                        {
                            "order_id": oid,
                            "channel": ch.channel,
                            "order_date": (month + timedelta(days=rng.randint(0, 27))).isoformat(),
                            "promised_date": (month + timedelta(days=rng.randint(2, 10))).isoformat(),
                        }
                    )
                    consumer_lines.append(
                        {
                            "order_line_id": f"{oid}-L1",
                            "order_id": oid,
                            "sku_id": sku["sku_id"],
                            "channel": ch.channel,
                            "requested_qty": q,
                            "shipped_qty": shipped_q,
                            "accepted_qty": shipped_q,
                            "on_time": "Y" if rng.random() < on_time_fill else "N",
                        }
                    )

    # When the brand has no trade-PO channels, still emit root-cause rows from
    # consumer shortfalls so the Lean Action engine has evidence.
    consumer_causes: list[dict] = []
    has_po_channel = any(
        ch.channel_type in ("quick_commerce_po", "retail_po") for ch in profile.channel_fills
    )
    if not has_po_channel and consumer_lines:
        shorts = [
            row
            for row in consumer_lines
            if int(row["requested_qty"]) > int(row["accepted_qty"])
        ]
        shorts.sort(
            key=lambda row: int(row["requested_qty"]) - int(row["accepted_qty"]),
            reverse=True,
        )
        for row in shorts[:20]:
            gap = int(row["requested_qty"]) - int(row["accepted_qty"])
            primary = "insufficient_warehouse_stock"
            stage = "allocation"
            if family == "picking":
                primary = "warehouse_picking_failure"
                stage = "picking"
            elif family == "supplier delays":
                primary = "supplier_or_production_delay"
                stage = "supply"
            elif family == "appointments":
                primary = "appointment_or_timeliness_issue"
                stage = "fulfilment"
            elif family == "master-data validation":
                primary = "commercial_validation_block"
                stage = "commercial_validation"
            elif family == "expiry planning":
                primary = "receiving_damage_or_rejection"
                stage = "receiving"
            consumer_causes.append(
                {
                    "cause_id": f"{profile.brand_id}-CC-{cause_seq}",
                    "order_id": row["order_id"],
                    "order_line_id": row["order_line_id"],
                    "sku_id": row["sku_id"],
                    "channel": row["channel"],
                    "failure_stage": stage,
                    "root_cause": primary,
                    "affected_units": gap,
                    "confidence": "medium",
                }
            )
            cause_seq += 1

    # Channel overview (full period)
    overview = []
    by_ch: dict[str, dict] = {}
    for row in channel_kpis:
        b = by_ch.setdefault(
            row["channel"],
            {"requested": 0, "dispatched": 0, "accepted": 0, "on_time": 0, "type": row["channel_type"]},
        )
        b["requested"] += row["requested_units"]
        b["dispatched"] += row["dispatched_units"]
        b["accepted"] += row["accepted_units"]
        b["on_time"] += row["on_time_accepted_units"]
    for ch_name, b in by_ch.items():
        r = b["requested"] or 1
        overview.append(
            {
                "brand_id": profile.brand_id,
                "channel": ch_name,
                "channel_type": b["type"],
                "requested_units": b["requested"],
                "dispatch_fill_pct": round(100 * b["dispatched"] / r, 2),
                "accepted_fill_pct": round(100 * b["accepted"] / r, 2),
                "on_time_unit_fill_pct": round(100 * b["on_time"] / r, 2),
            }
        )

    _write_csv(out_dir / "Monthly_Channel_KPIs.csv", channel_kpis)
    _write_csv(out_dir / "RCA_Channel_Overview.csv", overview)
    _write_csv(out_dir / "Trade_POs.csv", trade_pos)
    _write_csv(out_dir / "Trade_PO_Lines.csv", trade_po_lines)
    _write_csv(out_dir / "RCA_Trade_Causes.csv", causes)
    _write_csv(out_dir / "RCA_Trade_PO_Summary.csv", po_summaries)
    _write_csv(out_dir / "RCA_Trade_Service_Exceptions.csv", service_exceptions)
    _write_csv(out_dir / "Customer_Orders.csv", consumer_orders)
    _write_csv(out_dir / "Customer_Lines.csv", consumer_lines)
    _write_csv(out_dir / "RCA_Consumer_Causes.csv", consumer_causes)

    unrecognised = [
        ch.channel
        for ch in profile.channel_fills
        if ch.channel_type == "other" or (ch.notes or "").startswith("unrecognised")
    ]

    # Manifest for the brand data pack
    manifest = {
        "brand_id": profile.brand_id,
        "brand_name": profile.brand_name,
        "region": profile.region,
        "country": profile.country,
        "industry": profile.industry,
        "currency": profile.currency,
        "arr_local": profile.arr_local,
        "arr_band_label": profile.arr_band_label,
        "data_tier": profile.data_tier,
        "source": profile.source,
        "schema_reference": "lab/data/crunchco_reference (shapes & RCA principles only)",
        "tables": [
            "SKU_Master.csv",
            "Locations.csv",
            "Monthly_Channel_KPIs.csv",
            "RCA_Channel_Overview.csv",
            "Trade_POs.csv",
            "Trade_PO_Lines.csv",
            "RCA_Trade_Causes.csv",
            "RCA_Trade_PO_Summary.csv",
            "RCA_Trade_Service_Exceptions.csv",
            "Customer_Orders.csv",
            "Customer_Lines.csv",
            "RCA_Consumer_Causes.csv",
        ],
        "counts": {
            "skus": len(skus),
            "warehouses": profile.warehouse_count,
            "trade_pos": len(trade_pos),
            "consumer_orders": len(consumer_orders),
            "cause_rows": len(causes),
            "consumer_cause_rows": len(consumer_causes),
        },
        "unrecognised_channels": unrecognised,
        "note": "Synthetic Level-2-lite. Not real company data. OTIF unit fill ≠ order-level OTIF.",
    }
    (out_dir / "DATASET_MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (out_dir / "operating_profile.json").write_text(
        profile.model_dump_json(indent=2), encoding="utf-8"
    )
    return out_dir
