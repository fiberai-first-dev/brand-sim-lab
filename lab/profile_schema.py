"""Operating profile schema — filled by Phase A brand interview (or dry-run defaults)."""
from __future__ import annotations

import warnings
from typing import Literal

from pydantic import BaseModel, Field


ProblemFamily = Literal[
    "stock availability",
    "allocation",
    "supplier delays",
    "appointments",
    "master-data validation",
    "picking",
    "expiry planning",
    "variant allocation",
]


class ChannelFillClaim(BaseModel):
    channel: str
    channel_type: Literal[
        "owned_d2c", "marketplace", "quick_commerce_po", "retail_po", "other"
    ] = "other"
    usual_dispatch_fill_pct: float = Field(ge=50, le=100)
    usual_accepted_fill_pct: float = Field(ge=50, le=100)
    usual_on_time_unit_fill_pct: float = Field(ge=0, le=100)
    notes: str = ""


class OperatingProfile(BaseModel):
    brand_id: str
    brand_name: str
    fictional: bool = True
    region: str
    country: str
    currency: str
    industry: str
    customer_maturity: str = "growth"
    arr_local: float = Field(description="Annual revenue in local currency units")
    arr_band_label: str
    channels: list[str]
    channel_fills: list[ChannelFillClaim]
    sku_count: int = Field(ge=5, le=500)
    warehouse_count: int = Field(ge=1, le=8)
    observation_months: int = Field(default=6, ge=3, le=12)
    lead_time_days: int = 5
    replenishment_cycle_days: int = 7
    demand_volatility: float = 0.25
    primary_pain: str
    seeded_problem_family: str
    constraint: str
    hidden_tradeoff: str
    exception_types_claimed: list[str] = Field(
        default_factory=lambda: ["stock_shortfall", "allocation_gap"]
    )
    data_tier: Literal["A", "B", "C"] = "B"
    source: Literal["dry-run-default", "live-interview", "calibrated-seed"] = "calibrated-seed"


REGION_META = {
    "India": {"currency": "INR", "symbol": "₹", "arr_lo": 2e7, "arr_hi": 10e7, "label": "₹2–10 Cr ARR"},
    "USA": {"currency": "USD", "symbol": "$", "arr_lo": 5e5, "arr_hi": 3e6, "label": "$0.5–3M ARR"},
    "Europe": {"currency": "EUR", "symbol": "€", "arr_lo": 4e5, "arr_hi": 2.5e6, "label": "€0.4–2.5M ARR"},
    "Middle East": {"currency": "USD", "symbol": "$", "arr_lo": 4e5, "arr_hi": 2e6, "label": "$0.4–2M ARR"},
    "Asia-Pacific": {"currency": "USD", "symbol": "$", "arr_lo": 4e5, "arr_hi": 2e6, "label": "$0.4–2M ARR equiv."},
}


# Longer / more specific phrases first so "Flipkart Minutes" ≠ Flipkart marketplace.
CHANNEL_TYPE_RULES: list[tuple[str, str]] = [
    ("flipkart minutes", "quick_commerce_po"),
    ("instamart", "quick_commerce_po"),
    ("blinkit", "quick_commerce_po"),
    ("zepto", "quick_commerce_po"),
    ("quick commerce", "quick_commerce_po"),
    ("quick-commerce", "quick_commerce_po"),
    ("modern trade", "retail_po"),
    ("general trade", "retail_po"),
    ("distributor", "retail_po"),
    ("supermarket", "retail_po"),
    ("pharmacy", "retail_po"),
    ("sephora", "retail_po"),
    ("specialty", "retail_po"),
    ("grocery", "retail_po"),
    ("offline", "retail_po"),
    ("physical", "retail_po"),
    ("pet shop", "retail_po"),
    ("retail", "retail_po"),
    ("pet", "retail_po"),
    ("subscriptions", "owned_d2c"),
    ("subscription", "owned_d2c"),
    ("d2c", "owned_d2c"),
    ("shopify", "owned_d2c"),
    ("website", "owned_d2c"),
    ("best buy", "marketplace"),
    ("amazon", "marketplace"),
    ("flipkart", "marketplace"),
    ("myntra", "marketplace"),
    ("nykaa", "marketplace"),
    ("walmart", "marketplace"),
    ("target", "marketplace"),
    ("zalando", "marketplace"),
    ("rakuten", "marketplace"),
    ("coupang", "marketplace"),
    ("tokopedia", "marketplace"),
    ("shopee", "marketplace"),
    ("noon", "marketplace"),
    ("marketplace", "marketplace"),
]

# Back-compat alias for older callers that imported the dict.
CHANNEL_TYPE_HINTS = {key: ctype for key, ctype in CHANNEL_TYPE_RULES}


FAMILY_EXCEPTIONS = {
    "stock availability": ["stock_shortfall", "allocation_gap"],
    "allocation": ["allocation_gap", "stock_shortfall"],
    "supplier delays": ["supplier_delay", "stock_shortfall"],
    "appointments": ["appointment_miss", "late_acceptance"],
    "master-data validation": ["commercial_block", "sku_mismatch"],
    "picking": ["picking_shortfall", "dispatch_exception"],
    "expiry planning": ["expiry_constraint", "stock_shortfall"],
    "variant allocation": ["variant_stockout", "allocation_gap"],
}


INDUSTRY_SKU = {
    "Snacking": 36,
    "Beauty & personal care": 48,
    "Apparel": 80,
    "Fashion": 70,
    "Supplements": 28,
    "Pet care": 32,
    "Home & living": 40,
    "Baby & parenting": 36,
    "Consumer electronics": 24,
    "Sports & outdoors": 40,
    "Multi-category retail": 90,
    "Personal care": 40,
    "Health foods": 30,
}


def infer_channel_type(name: str) -> str:
    """Map a channel label to a generator type. Unrecognised names → ``other`` + warn."""
    low = (name or "").lower()
    for key, ctype in CHANNEL_TYPE_RULES:
        if key in low:
            return ctype
    warnings.warn(
        f"Unrecognised channel name {name!r}; treating as 'other' "
        "(not dropped — consumer path still runs; add a synonym in CHANNEL_TYPE_RULES)",
        stacklevel=2,
    )
    return "other"


def default_fill_for_channel(channel: str, family: str) -> ChannelFillClaim:
    ctype = infer_channel_type(channel)
    # Growth-stage baselines: good but not ideal; q-com/retail slightly worse + weaker OTIF
    if ctype == "owned_d2c":
        d, a, o = 96.5, 96.5, 78.0
    elif ctype == "marketplace":
        d, a, o = 95.0, 95.0, 72.0
    elif ctype == "quick_commerce_po":
        d, a, o = 92.5, 92.0, 35.0
    elif ctype == "retail_po":
        d, a, o = 93.0, 92.5, 65.0
    else:
        d, a, o = 94.0, 93.5, 70.0
    if family in ("stock availability", "allocation"):
        d -= 1.5
        a -= 1.5
    if family == "appointments":
        o -= 15.0
    if family == "picking":
        d -= 1.0
        a -= 1.0
    if family == "master-data validation":
        a -= 2.0
    notes = "unrecognised_channel" if ctype == "other" else ""
    return ChannelFillClaim(
        channel=channel,
        channel_type=ctype,  # type: ignore[arg-type]
        usual_dispatch_fill_pct=round(max(80.0, d), 1),
        usual_accepted_fill_pct=round(max(78.0, a), 1),
        usual_on_time_unit_fill_pct=round(max(15.0, o), 1),
        notes=notes,
    )


def profile_from_brand_seed(brand: dict, data_tier: str = "B") -> OperatingProfile:
    meta = REGION_META.get(brand["region"], REGION_META["Asia-Pacific"])
    # Deterministic ARR inside band from brand id number
    n = int(brand["id"][1:])
    t = ((n * 37) % 100) / 100.0
    arr = meta["arr_lo"] + t * (meta["arr_hi"] - meta["arr_lo"])
    family = brand.get("seeded_problem_family", "stock availability")
    channels = brand["channels"]
    sku = INDUSTRY_SKU.get(brand["industry"], 36)
    # Scale SKUs lightly with ARR position
    sku = int(sku * (0.85 + 0.3 * t))
    wh = 2 if arr > (meta["arr_lo"] + meta["arr_hi"]) / 2 else 1
    if brand["region"] in ("India", "USA", "Europe") and n % 3 == 0:
        wh = max(wh, 2)
    return OperatingProfile(
        brand_id=brand["id"],
        brand_name=brand["name"],
        region=brand["region"],
        country=brand["country"],
        currency=meta["currency"],
        industry=brand["industry"],
        customer_maturity="growth",
        arr_local=round(arr, 2),
        arr_band_label=meta["label"],
        channels=channels,
        channel_fills=[default_fill_for_channel(c, family) for c in channels],
        sku_count=sku,
        warehouse_count=wh,
        observation_months=6,
        lead_time_days=int(brand.get("lead_time_days", 5)),
        replenishment_cycle_days=int(brand.get("replenishment_cycle_days", 7)),
        demand_volatility=float(brand.get("demand_volatility", 0.25)),
        primary_pain=brand["primary_pain"],
        seeded_problem_family=family,
        constraint=brand["constraint"],
        hidden_tradeoff=brand["hidden_tradeoff"],
        exception_types_claimed=FAMILY_EXCEPTIONS.get(
            family, ["stock_shortfall", "allocation_gap"]
        ),
        data_tier=data_tier,  # type: ignore[arg-type]
        source="calibrated-seed",
    )
