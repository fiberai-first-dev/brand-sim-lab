"""Orchestrator — M1+M2+M3 (+ optional M4/M5) into ranked recommendation cards."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .adapters.brand_rca import load_exceptions
from .log_optional import append_recommendation_log
from .outcomes import observational_outcome
from .ownership import brand_config_from_seed, resolve_owner
from .playbooks import PLAYBOOKS, select_playbooks
from .prioritize import priority_score, score_components

CONFIG_VERSION = "lean_action_engine_v1"


def _stable_id(brand_id: str, flag_id: str, playbook_id: str, snap: str) -> str:
    raw = f"{brand_id}|{flag_id}|{playbook_id}|{CONFIG_VERSION}|{snap}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def _format_instruction(template: str, exc: dict, missing: list[str]) -> str:
    ordered = exc.get("ordered_qty")
    fulfilled = exc.get("fulfilled_qty")
    gap = None
    if ordered is not None and fulfilled is not None:
        gap = max(0.0, float(ordered) - float(fulfilled))
    return template.format(
        sku=exc.get("sku") or "unknown_sku",
        channel=exc.get("channel") or "unknown_channel",
        ordered=ordered if ordered is not None else "n/a",
        fulfilled=fulfilled if fulfilled is not None else "n/a",
        gap=int(gap) if gap is not None else "n/a",
        po_id=(exc.get("source_record_refs") or ["n/a"])[0] or "n/a",
        missing=", ".join(missing) or "none",
    )


def build_brand_recommendations(
    brand: dict,
    data_dir: Path | str,
    profile: dict | None = None,
    review: dict | None = None,
    *,
    log_dir: Path | None = None,
    max_cards: int = 3,
) -> dict:
    data_dir = Path(data_dir)
    family = brand.get("seeded_problem_family") or "stock availability"
    config = brand_config_from_seed(brand, profile)
    exceptions = load_exceptions(data_dir, brand["id"], family, limit=5)
    cards: list[dict] = []
    requirement_trace = _requirement_trace(review, family)

    for exc in exceptions:
        cause = (exc.get("cause_candidates") or [{}])[0]
        cause_code = str(cause.get("code") or "unknown")
        missing = list(exc.get("missing_fields") or [])
        playbooks = select_playbooks(cause_code, family)
        # Prefer diagnose only when cause unknown or core qty evidence missing
        thin = (
            cause_code.lower() in {"unknown", "insufficient_evidence"}
            or exc.get("ordered_qty") is None
            or exc.get("sku") in {None, "unknown_sku", "top_sku_unknown"}
        )
        if thin:
            playbooks = [PLAYBOOKS["DIAGNOSE_INSUFFICIENT_EVIDENCE"]] + [
                p for p in playbooks if p["playbook_id"] != "DIAGNOSE_INSUFFICIENT_EVIDENCE"
            ]
        for pb in playbooks[:1]:
            ordered = float(exc.get("ordered_qty") or 0)
            fulfilled = float(exc.get("fulfilled_qty") or 0)
            gap = max(0.0, ordered - fulfilled)
            comps = score_components(
                gap_units=gap or float((exc.get("cause_candidates") or [{}])[0].get("confidence", 0) * 40),
                ordered=ordered or 100.0,
                confidence=exc.get("confidence_label"),
                missing_fields=missing,
                has_prereqs=pb["playbook_id"] != "DIAGNOSE_INSUFFICIENT_EVIDENCE",
            )
            pri = priority_score(comps)
            owner = resolve_owner(
                config,
                cause=cause_code,
                action_type=pb.get("action_type") or "diagnose",
                capability=pb.get("owner_capability") or "operations",
            )
            snap = hashlib.sha256(
                json.dumps(
                    {"flag": exc.get("flag_id"), "cause": cause_code, "gap": gap},
                    sort_keys=True,
                ).encode()
            ).hexdigest()[:12]
            instruction = _format_instruction(pb["instruction_template"], exc, missing)
            rec = {
                "recommendation_id": _stable_id(
                    brand["id"], str(exc.get("flag_id")), pb["playbook_id"], snap
                ),
                "brand_id": brand["id"],
                "flag_id": exc.get("flag_id"),
                "config_version": CONFIG_VERSION,
                "channel": exc.get("channel"),
                "sku": exc.get("sku"),
                "cause": {
                    "code": cause_code,
                    "confidence": cause.get("confidence"),
                    "observed": True,
                },
                "owner": owner,
                "action": {
                    "playbook_id": pb["playbook_id"],
                    "instruction": instruction,
                    "prerequisites": pb.get("prerequisites") or [],
                    "execution_mode": "human_only",
                    "action_type": pb.get("action_type"),
                },
                "priority": pri,
                "expected_impact": {
                    "type": "units_at_risk",
                    "value": int(gap) if gap else None,
                    "basis": "ordered minus fulfilled (not guaranteed recoverable)",
                    "currency": config.get("currency"),
                    "slot": "observed" if gap else "not_available",
                },
                "evidence_refs": exc.get("source_record_refs") or [],
                "data_gaps": missing,
                "measurement_plan": {
                    "baseline": "unfilled_units_and_channel_fill",
                    "follow_up": "next_available_snapshot",
                },
                "input_snapshot_hash": snap,
                "is_demo_fixture": False,
                "data_source": exc.get("data_source"),
            }
            rec["outcome"] = observational_outcome(data_dir, rec)
            if log_dir is not None:
                append_recommendation_log(Path(log_dir) / f"{brand['id']}_recommendations.jsonl", rec)
            cards.append(rec)

    cards.sort(key=lambda c: -((c.get("priority") or {}).get("score") or 0))
    cards = cards[:max_cards]
    return {
        "brand_id": brand["id"],
        "brand_name": brand["name"],
        "config": config,
        "family": family,
        "extension": "Lean Owner & Action Recommendation Engine",
        "capabilities": ["M1_ownership", "M2_playbooks", "M3_priority", "M4_optional_log", "M5_outcomes"],
        "exclusions": ["no_tickets", "no_writeback", "no_escalation_timers"],
        "recommendations": cards,
        "requirement_trace": requirement_trace,
        "card_count": len(cards),
    }


def _requirement_trace(review: dict | None, family: str) -> list[dict]:
    review = review or {}
    rows = []
    for i, feat in enumerate(review.get("features") or [], start=1):
        name = feat.get("feature") if isinstance(feat, dict) else str(feat)
        mapped = {
            "Supplier lead-time monitoring": "SUPPLIER_ETA_RECHECK",
            "Automated reorder alerts": "STOCK_COVER_RECHECK",
            "Expiry-aware replenishment": "FEFO_EXPIRY_REVIEW",
            "Cross-channel inventory allocation": "ALLOCATION_RULE_REVIEW",
            "Receiving appointment tracking": "APPOINTMENT_REBOOK",
            "Warehouse picking exception detection": "PICK_EXCEPTION_REVIEW",
            "Retail PO commercial validation": "MASTER_DATA_CORRECTION",
            "SKU-level stockout RCA": "STOCK_COVER_RECHECK",
            "OTIF service dashboard": "partially_demonstrated_via_kpi",
        }.get(name, "not_implemented")
        status = (
            "demonstrated"
            if mapped not in {"not_implemented", "partially_demonstrated_via_kpi"}
            else mapped
            if mapped == "partially_demonstrated_via_kpi"
            else "not_implemented"
        )
        rows.append(
            {
                "requirement_id": f"REQ-B{i:02d}",
                "source_phase": "B",
                "requirement": name,
                "mapped_module": mapped,
                "status": status if status != "partially_demonstrated_via_kpi" else "partially_demonstrated",
            }
        )
    if not rows:
        rows.append(
            {
                "requirement_id": "REQ-FAM",
                "source_phase": "A",
                "requirement": family,
                "mapped_module": "family_default_playbook",
                "status": "demonstrated",
            }
        )
    # Explicit out-of-scope honesty
    rows.append(
        {
            "requirement_id": "REQ-SCOPE",
            "source_phase": "C",
            "requirement": "Realtime ERP writeback / automatic PO execution / causal ROI",
            "mapped_module": "out_of_scope_poc",
            "status": "not_implemented",
        }
    )
    return rows


def render_recommendation_cards(payload: dict) -> str:
    lines = [
        f"LEAN ACTION ENGINE — {payload.get('brand_name')} ({payload.get('brand_id')})",
        f"Test family: {payload.get('family')}",
        "Scope: read-only recommendations (M1–M5). No tickets, no ERP writeback, no fake ROI.",
        "",
    ]
    for i, rec in enumerate(payload.get("recommendations") or [], start=1):
        owner = rec.get("owner") or {}
        action = rec.get("action") or {}
        pri = rec.get("priority") or {}
        impact = rec.get("expected_impact") or {}
        outcome = rec.get("outcome") or {}
        lines += [
            f"### Recommendation card {i}",
            f"- What happened: cause `{(rec.get('cause') or {}).get('code')}` on "
            f"{rec.get('channel')} / {rec.get('sku')} (flag {rec.get('flag_id')})",
            f"- Why we believe this: confidence={(rec.get('cause') or {}).get('confidence')}; "
            f"evidence={rec.get('evidence_refs')}; source={rec.get('data_source')}",
            f"- Concrete intervention: [{action.get('playbook_id')}] {action.get('instruction')}",
            f"- Who can act: {owner.get('role')} "
            f"(needs_review={owner.get('needs_review')}; person={owner.get('person')})",
            f"- Check first: {action.get('prerequisites')}",
            f"- Urgency/priority: score={pri.get('score')}/100 band={pri.get('band')} "
            f"rationale={pri.get('rationale')} version={pri.get('scoring_version')}",
            f"- Impact at risk: {impact.get('value')} {impact.get('type')} "
            f"({impact.get('basis')}; slot={impact.get('slot')})",
            f"- Data gaps: {rec.get('data_gaps') or []}",
            f"- Measurement: {rec.get('measurement_plan')}; outcome status={outcome.get('status')}",
            f"- Execution mode: {action.get('execution_mode')}",
            "",
        ]
    lines.append("Requirement trace (Phase B → demo):")
    for row in payload.get("requirement_trace") or []:
        lines.append(
            f"- {row.get('requirement_id')}: {row.get('requirement')} → "
            f"{row.get('mapped_module')} [{row.get('status')}]"
        )
    return "\n".join(lines)
