"""Number-word normalisation, soft out-of-range saves, derived slots hidden."""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lab.core.library import FactSheet, load_library  # noqa: E402
from lab.core.session import (  # noqa: E402
    SlotExtraction,
    SlotValue,
    _stated_facts_block,
    _validate_extraction,
    _validate_slot_value,
    normalize_number_words,
)


def test_normalize_number_words_examples():
    assert "1" in normalize_number_words("one central warehouse")
    assert normalize_number_words("a single warehouse").startswith("1")
    assert "2" in normalize_number_words("a couple of nodes")
    assert "6" in normalize_number_words("six days lead time")


def test_evidence_accepts_number_words():
    library = load_library()
    brand = next(b for b in library.roster.brands if b.id == "B01")
    reply = "We run one central warehouse for every channel."
    extracted = SlotExtraction(
        items=[
            SlotValue(
                slot="warehouses",
                value_text=None,
                value_list=None,
                value_number=1.0,
                evidence="one central warehouse",
            )
        ]
    )
    values, evidence, still, _ = _validate_extraction(
        brand, ["warehouses"], extracted, brand_replies=reply
    )
    assert values["warehouses"] == 1
    assert still == []
    assert "one" in evidence["warehouses"].lower() or "1" in evidence["warehouses"]


def test_out_of_range_saved_with_note_not_hard_reject():
    library = load_library()
    brand = next(b for b in library.roster.brands if b.id == "B01")
    # Roster warehouses max is 3; 5 is outside roster but within 10x.
    reply = "We operate 5 warehouses across the country."
    extracted = SlotExtraction(
        items=[
            SlotValue(
                slot="warehouses",
                value_text=None,
                value_list=None,
                value_number=5.0,
                evidence="We operate 5 warehouses",
            )
        ]
    )
    values, evidence, still, _ = _validate_extraction(
        brand, ["warehouses"], extracted, brand_replies=reply
    )
    assert values["warehouses"] == 5
    assert still == []
    assert "outside roster range" in evidence["warehouses"]

    # Hard reject: <= 0
    bad, err, _ = _validate_slot_value(brand, "warehouses", 0)
    assert bad is None
    assert err and "hard bounds" in err

    # Hard reject: > 10x max (max 3 → 30)
    bad2, err2, _ = _validate_slot_value(brand, "warehouses", 40)
    assert bad2 is None
    assert err2 and "hard bounds" in err2


def test_six_days_via_number_words():
    library = load_library()
    brand = next(b for b in library.roster.brands if b.id == "B01")
    reply = "Typical supplier lead time is six days."
    extracted = SlotExtraction(
        items=[
            SlotValue(
                slot="lead_time_days",
                value_text=None,
                value_list=None,
                value_number=6.0,
                evidence="six days",
            )
        ]
    )
    values, evidence, still, _ = _validate_extraction(
        brand, ["lead_time_days"], extracted, brand_replies=reply
    )
    assert values["lead_time_days"] == 6
    assert still == []
    assert "six" in evidence["lead_time_days"].lower()


def test_derived_slots_omitted_from_stated_facts():
    sheet = FactSheet(
        brand_id="B01",
        slots={
            "channels": ["Amazon"],
            "warehouses": 1,
            "demand_volatility": 0.22,
            "replenishment_cycle_days": 6,
        },
        locked_slots=[
            "channels",
            "warehouses",
            "demand_volatility",
            "replenishment_cycle_days",
        ],
    )
    block = _stated_facts_block(
        sheet,
        run_slot_answers={"demand_volatility": 0.3, "sku_count": 40},
    )
    assert "channels: ['Amazon']" in block or "channels: [Amazon]" in block or "Amazon" in block
    assert "warehouses: 1" in block
    assert "sku_count: 40" in block
    assert "demand_volatility" not in block
    assert "replenishment_cycle_days" not in block
