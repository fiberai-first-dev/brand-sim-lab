"""Load every YAML file under lab/library/ through the pydantic loader."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[1]
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from core.library import (  # noqa: E402
    FactSheet,
    KNOWN_SLOT_NAMES,
    LibraryError,
    load_library,
)


class TestLibraryLoad(unittest.TestCase):
    def test_load_all_library_files(self):
        lib = load_library()
        self.assertGreaterEqual(len(lib.roster.brands), 1)
        self.assertIn("fill_rate_otif", lib.problems)
        self.assertIn("lean_action_engine_v1", lib.proposals)
        self.assertIsInstance(lib.fact_sheets, dict)

        problem = lib.problems["fill_rate_otif"]
        self.assertIn("SKU-level stockout RCA", problem.known_features)
        self.assertEqual(set(problem.slots_needed), set(KNOWN_SLOT_NAMES))

        proposal = lib.proposals["lean_action_engine_v1"]
        self.assertEqual(proposal.problem_id, "fill_rate_otif")
        self.assertEqual(len(proposal.capabilities), 5)
        self.assertTrue(proposal.pitch.strip())
        self.assertGreaterEqual(len(proposal.asks), 1)
        self.assertGreaterEqual(len(proposal.close_questions), 1)
        self.assertNotIn("demo_brief_sections", proposal.model_dump())
        self.assertEqual(
            set(proposal.change_policy.allowed),
            {"filters", "tab_order", "card_clarity", "export", "caveats"},
        )
        self.assertGreaterEqual(proposal.change_policy.max_per_round, 1)
        self.assertTrue(lib.problems["fill_rate_otif"].interview_focus.strip())

        for brand in lib.roster.brands:
            self.assertTrue(brand.identity.id)
            self.assertTrue(brand.identity.name)
            self.assertNotIn("seeded_problem_family", brand.identity.model_dump())
            self.assertTrue(brand.persona.constraint)
            self.assertTrue(brand.persona.hidden_tradeoff)
            self.assertGreaterEqual(len(brand.slots.channels.candidates), 2)
            self.assertIsNotNone(brand.slots.sku_count.hint)
            self.assertGreaterEqual(len(brand.slots.primary_pain.candidates), 1)

        brands_json = LAB_ROOT / "brands.json"
        if brands_json.is_file():
            expected = len(json.loads(brands_json.read_text(encoding="utf-8")))
            self.assertEqual(len(lib.roster.brands), expected)

    def test_fact_sheet_schema(self):
        sheet = FactSheet(
            brand_id="B01",
            slots={
                "channels": ["Shopify", "Blinkit"],
                "sku_count": 34,
                "warehouses": 1,
                "lead_time_days": 4,
                "replenishment_cycle_days": 6,
                "demand_volatility": 0.23,
                "primary_pain": "bestseller stockouts across quick commerce",
                "sku_mix": ["bestsellers", "seasonal flavours"],
            },
            source_turn_ids={
                "channels": ["phase_a_r1", "phase_a_r2"],
                "sku_count": ["phase_a_r1"],
            },
            filled_at="2026-11-29T12:00:00Z",
            locked=False,
        )
        self.assertEqual(sheet.brand_id, "B01")
        self.assertFalse(sheet.locked)
        self.assertEqual(sheet.source_turn_ids["channels"], ["phase_a_r1", "phase_a_r2"])

    def test_fact_sheet_rejects_unknown_slot(self):
        with self.assertRaises(Exception):
            FactSheet(brand_id="B01", slots={"otif_score": 0.9})

    def test_missing_roster_is_plain_english(self):
        with self.assertRaises(LibraryError) as ctx:
            load_library(LAB_ROOT / "library" / "does_not_exist")
        msg = str(ctx.exception)
        self.assertIn("Library folder not found", msg)


if __name__ == "__main__":
    unittest.main()
