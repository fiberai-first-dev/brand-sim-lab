"""M2 — Root-cause-specific action playbooks (advisory, human-only)."""
from __future__ import annotations

PLAYBOOKS: dict[str, dict] = {
    "STOCK_COVER_RECHECK": {
        "playbook_id": "STOCK_COVER_RECHECK",
        "cause_codes": ["insufficient_warehouse_stock", "stockout", "stock_availability"],
        "families": ["stock availability"],
        "action_type": "mitigate",
        "instruction_template": (
            "Review stock-cover shortfall for {sku} on {channel}: ordered {ordered}, "
            "fulfilled {fulfilled} (gap {gap}). Confirm free vs committed stock and "
            "whether a feasible reorder or redistribution review is warranted."
        ),
        "prerequisites": ["inventory_by_location", "committed_stock", "replenishment_lead_time"],
        "owner_capability": "inventory_planning",
        "contraindications": [],
    },
    "SUPPLIER_ETA_RECHECK": {
        "playbook_id": "SUPPLIER_ETA_RECHECK",
        "cause_codes": ["supplier_delay", "late_po", "supplier delays"],
        "families": ["supplier delays"],
        "action_type": "diagnose",
        "instruction_template": (
            "Confirm revised supplier ETA for {sku} / PO {po_id} on {channel}. "
            "Assess approved contingency stock only if ETA slip exceeds brand lead-time buffer. "
            "Do not auto-expedite; escalate for human approval."
        ),
        "prerequisites": ["supplier_PO_status", "receipt_history"],
        "owner_capability": "procurement",
        "contraindications": [],
    },
    "ALLOCATION_RULE_REVIEW": {
        "playbook_id": "ALLOCATION_RULE_REVIEW",
        "cause_codes": ["allocation", "channel_reservation", "variant_mismatch"],
        "families": ["allocation", "variant allocation"],
        "action_type": "mitigate",
        "instruction_template": (
            "Review reservation / channel allocation for {sku} on {channel}. "
            "Compare free vs reserved stock against channel commitments before any reallocation."
        ),
        "prerequisites": ["free_vs_reserved_stock", "channel_commitments"],
        "owner_capability": "channel_operations",
        "contraindications": [],
    },
    "PICK_EXCEPTION_REVIEW": {
        "playbook_id": "PICK_EXCEPTION_REVIEW",
        "cause_codes": ["warehouse_picking_failure", "pick_error", "picking"],
        "families": ["picking"],
        "action_type": "diagnose",
        "instruction_template": (
            "Surface pick-exception for {sku} at warehouse serving {channel}. "
            "Recommend bin/master-data check or re-pick process review for affected units ({gap})."
        ),
        "prerequisites": ["pick_records", "exception_log"],
        "owner_capability": "warehouse_operations",
        "contraindications": [],
    },
    "APPOINTMENT_REBOOK": {
        "playbook_id": "APPOINTMENT_REBOOK",
        "cause_codes": ["appointment_miss", "dock_delay", "cutoff_miss"],
        "families": ["appointments"],
        "action_type": "mitigate",
        "instruction_template": (
            "Identify booking/cutoff failure for PO {po_id} on {channel}. "
            "Recommend rebook or logistics coordination; do not auto-notify carrier."
        ),
        "prerequisites": ["slot_sla", "booking_records"],
        "owner_capability": "logistics",
        "contraindications": [],
    },
    "MASTER_DATA_CORRECTION": {
        "playbook_id": "MASTER_DATA_CORRECTION",
        "cause_codes": ["commercial_block", "sku_mismatch", "pack_size_error", "master_data"],
        "families": ["master-data validation"],
        "action_type": "diagnose",
        "instruction_template": (
            "Identify inconsistent SKU/pack attributes blocking {sku} on {channel}. "
            "Recommend controlled data-correction review with change authority; no silent writes."
        ),
        "prerequisites": ["source_target_values", "field_provenance"],
        "owner_capability": "catalogue_operations",
        "contraindications": [],
    },
    "FEFO_EXPIRY_REVIEW": {
        "playbook_id": "FEFO_EXPIRY_REVIEW",
        "cause_codes": ["expiry", "shelf_life", "near_expiry"],
        "families": ["expiry planning"],
        "action_type": "prevent",
        "instruction_template": (
            "Suggest FEFO / expiry-aware replenishment review for {sku} on {channel}. "
            "Do not recommend transfer if remaining shelf-life is unknown or below channel acceptance."
        ),
        "prerequisites": ["batch_expiry", "remaining_shelf_life"],
        "owner_capability": "inventory_quality",
        "contraindications": ["unknown_shelf_life_unsafe_transfer"],
    },
    "DIAGNOSE_INSUFFICIENT_EVIDENCE": {
        "playbook_id": "DIAGNOSE_INSUFFICIENT_EVIDENCE",
        "cause_codes": ["unknown", "insufficient_evidence"],
        "families": [],
        "action_type": "diagnose",
        "instruction_template": (
            "Evidence is insufficient for a specific intervention on {channel}/{sku}. "
            "Collect missing fields before recommending quantity-specific action: {missing}."
        ),
        "prerequisites": [],
        "owner_capability": "operations",
        "contraindications": [],
    },
}

FAMILY_DEFAULT_PLAYBOOK = {
    "stock availability": "STOCK_COVER_RECHECK",
    "allocation": "ALLOCATION_RULE_REVIEW",
    "variant allocation": "ALLOCATION_RULE_REVIEW",
    "supplier delays": "SUPPLIER_ETA_RECHECK",
    "appointments": "APPOINTMENT_REBOOK",
    "master-data validation": "MASTER_DATA_CORRECTION",
    "picking": "PICK_EXCEPTION_REVIEW",
    "expiry planning": "FEFO_EXPIRY_REVIEW",
}


def select_playbooks(cause_code: str, family: str) -> list[dict]:
    code = (cause_code or "").lower()
    fam = (family or "").lower()
    matched = []
    for pb in PLAYBOOKS.values():
        if pb["playbook_id"] == "DIAGNOSE_INSUFFICIENT_EVIDENCE":
            continue
        if any(c in code for c in pb["cause_codes"]) or fam in [f.lower() for f in pb["families"]]:
            matched.append(pb)
    if not matched:
        default_id = FAMILY_DEFAULT_PLAYBOOK.get(family) or FAMILY_DEFAULT_PLAYBOOK.get(fam)
        if default_id and default_id in PLAYBOOKS:
            matched.append(PLAYBOOKS[default_id])
        else:
            matched.append(PLAYBOOKS["DIAGNOSE_INSUFFICIENT_EVIDENCE"])
    return matched[:3]
