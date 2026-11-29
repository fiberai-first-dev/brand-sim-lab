"""Load every YAML file under lab/library/ through the pydantic loader."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[1]
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from core.library import LibraryError, load_library  # noqa: E402


class TestLibraryLoad(unittest.TestCase):
    def test_load_all_library_files(self):
        lib = load_library()
        self.assertGreaterEqual(len(lib.roster.brands), 1)
        self.assertIn("fill_rate_otif", lib.problems)
        self.assertIn("lean_action_engine_v1", lib.proposals)

        problem = lib.problems["fill_rate_otif"]
        self.assertIn("SKU-level stockout RCA", problem.known_features)
        self.assertIn("stock availability", problem.family_modules)
        self.assertEqual(
            problem.feature_to_modules["OTIF service dashboard"],
            ["otif_service"],
        )

        proposal = lib.proposals["lean_action_engine_v1"]
        self.assertEqual(proposal.problem_id, "fill_rate_otif")
        self.assertEqual(len(proposal.capabilities), 5)
        self.assertEqual({c.id for c in proposal.capabilities}, {"M1", "M2", "M3", "M4", "M5"})

        # Every brand has locked_facts + persona split
        for brand in lib.roster.brands:
            self.assertTrue(brand.locked_facts.channels)
            self.assertTrue(brand.persona.locale_vibe)

        # Roster brand count matches brands.json migration
        brands_json = LAB_ROOT / "brands.json"
        if brands_json.is_file():
            import json

            expected = len(json.loads(brands_json.read_text(encoding="utf-8")))
            self.assertEqual(len(lib.roster.brands), expected)

    def test_missing_roster_is_plain_english(self):
        with self.assertRaises(LibraryError) as ctx:
            load_library(LAB_ROOT / "library" / "does_not_exist")
        msg = str(ctx.exception)
        self.assertIn("Library folder not found", msg)


if __name__ == "__main__":
    unittest.main()
