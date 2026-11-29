"""M1 — Brand-specific ownership configuration (no assignment queue)."""
from __future__ import annotations

CAPABILITY_TO_ROLE = {
    "inventory_planning": "operations_lead",
    "procurement": "procurement_lead",
    "channel_operations": "operations_lead",
    "warehouse_operations": "warehouse_lead",
    "logistics": "logistics_lead",
    "catalogue_operations": "systems_lead",
    "inventory_quality": "operations_lead",
    "operations": "operations_lead",
}

FAMILY_OWNER = {
    "stock availability": "operations_lead",
    "allocation": "operations_lead",
    "variant allocation": "operations_lead",
    "supplier delays": "procurement_lead",
    "appointments": "logistics_lead",
    "master-data validation": "systems_lead",
    "picking": "warehouse_lead",
    "expiry planning": "operations_lead",
}


def brand_config_from_seed(brand: dict, profile: dict | None = None) -> dict:
    profile = profile or {}
    channels = profile.get("channels") or brand.get("channels") or []
    if channels and isinstance(channels[0], dict):
        channels = [c.get("name") or c.get("channel") for c in channels]
    roles = {
        "operations_lead": {"label": "Operations Lead", "person": None, "status": "proposed"},
        "procurement_lead": {"label": "Procurement Lead", "person": None, "status": "proposed"},
        "warehouse_lead": {"label": "Warehouse Lead", "person": None, "status": "proposed"},
        "logistics_lead": {"label": "Logistics Lead", "person": None, "status": "proposed"},
        "systems_lead": {"label": "Systems / Catalogue Lead", "person": None, "status": "proposed"},
    }
    # Small D2C teams often collapse roles
    lean = int(brand.get("sku_count_seed") or 50) < 80
    if lean:
        roles["procurement_lead"]["label"] = "Ops / Procurement (combined)"
        roles["warehouse_lead"]["label"] = "Ops / Warehouse (combined)"
    return {
        "brand_id": brand["id"],
        "brand_name": brand["name"],
        "currency": brand.get("currency") or profile.get("currency") or "USD",
        "timezone": profile.get("timezone") or "unknown",
        "channels": channels,
        "roles": roles,
        "default_owner_role": "operations_lead",
        "constraints": [
            "read_only_erp_wms",
            f"primary_pain:{brand.get('primary_pain')}",
            f"constraint:{brand.get('constraint')}",
        ],
        "family": brand.get("seeded_problem_family"),
    }


def resolve_owner(config: dict, *, cause: str, action_type: str, capability: str) -> dict:
    roles = config.get("roles") or {}
    role_key = CAPABILITY_TO_ROLE.get(capability) or FAMILY_OWNER.get(config.get("family") or "")
    role_key = role_key or config.get("default_owner_role") or "operations_lead"
    if role_key not in roles:
        return {
            "role": None,
            "person": None,
            "basis": "missing_role",
            "needs_review": True,
            "unknown": True,
        }
    meta = roles[role_key]
    return {
        "role": meta.get("label") or role_key,
        "role_key": role_key,
        "person": meta.get("person"),
        "basis": "brand_config",
        "needs_review": meta.get("status") == "proposed",
        "unknown": False,
        "cause": cause,
        "action_type": action_type,
    }
