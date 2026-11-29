"""Problem packs: interface, fact-sheet-driven data, talk-only, import shims."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LAB_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from lab.core.library import FactSheet, load_library  # noqa: E402
from lab.core.session import load_experiment, run_experiment  # noqa: E402
from lab.packs import PACK_REGISTRY, get_pack  # noqa: E402
from lab.packs.base import ProblemPack  # noqa: E402
from lab.packs import fill_rate as fill_rate_pack  # noqa: E402


class TestPackInterface(unittest.TestCase):
    def test_fill_rate_pack_satisfies_protocol(self):
        pack = get_pack("fill_rate")
        self.assertIsNotNone(pack)
        assert pack is not None
        self.assertIsInstance(pack, ProblemPack)
        self.assertIn("fill_rate", PACK_REGISTRY)
        app = pack.default_demo_app()
        self.assertTrue(app.is_file(), f"missing default demo app at {app}")
        self.assertEqual(app.name, "default_app.py")

    def test_null_pack_is_talk_only(self):
        self.assertIsNone(get_pack(None))
        self.assertIsNone(get_pack("null"))
        self.assertIsNone(get_pack(""))


class TestPackDataFromFactSheet(unittest.TestCase):
    def test_channels_match_fact_sheet(self):
        library = load_library()
        brand = next(b for b in library.roster.brands if b.id == "B01")
        problem = library.problems["fill_rate_otif"]
        channels = ["Website", "Amazon", "Flipkart"]
        sheet = FactSheet(
            brand_id="B01",
            slots={
                "channels": channels,
                "sku_mix": ["bestsellers", "seasonal flavours"],
                "sku_count": 34,
                "warehouses": 2,
                "lead_time_days": 5,
                "replenishment_cycle_days": 6,
                "demand_volatility": 0.2,
                "primary_pain": "fill rate dips on Amazon",
            },
            locked_slots=[
                "channels",
                "sku_count",
                "warehouses",
                "lead_time_days",
                "primary_pain",
            ],
            locked=True,
        )
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "B01" / "fill_rate_otif"
            data_dir = fill_rate_pack.generate_data(brand, sheet, problem, out)
            self.assertEqual(data_dir, out)
            overview = data_dir / "RCA_Channel_Overview.csv"
            self.assertTrue(overview.is_file())
            with overview.open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            found = {r["channel"] for r in rows}
            self.assertEqual(found, set(channels))

            # Hash reuse — second call must not rewrite when sheet unchanged
            marker = data_dir / fill_rate_pack.HASH_FILENAME
            self.assertTrue(marker.is_file())
            first_hash = marker.read_text(encoding="utf-8")
            mtime = overview.stat().st_mtime_ns
            again = fill_rate_pack.generate_data(brand, sheet, problem, out)
            self.assertEqual(again, out)
            self.assertEqual(marker.read_text(encoding="utf-8"), first_hash)
            self.assertEqual(overview.stat().st_mtime_ns, mtime)

            fp = fill_rate_pack.fingerprint(data_dir)
            self.assertIn("Amazon", fp)
            self.assertIn("accepted", fp)

            # Changing the sheet forces regenerate
            sheet.slots["channels"] = ["Amazon", "Blinkit"]
            fill_rate_pack.generate_data(brand, sheet, problem, out)
            with overview.open(encoding="utf-8") as f:
                rows2 = list(csv.DictReader(f))
            self.assertEqual({r["channel"] for r in rows2}, {"Amazon", "Blinkit"})


class TestDryRunUsesLibrarySheet(unittest.TestCase):
    def test_dry_run_reads_library_sheet_for_pack_data(self):
        """When a library fact sheet exists, dry-run reads it and builds pack data from it."""
        from lab.core.session import _load_fact_sheet  # noqa: WPS433

        library = load_library()
        sheet_path = library.root / "brands" / "fact_sheets" / "B01.yaml"
        self.assertTrue(sheet_path.is_file())
        before = sheet_path.read_bytes()
        lib_sheet = _load_fact_sheet(sheet_path, "B01")
        assert lib_sheet is not None
        lib_channels = set(lib_sheet.slots["channels"])

        path = LAB_ROOT / "experiments" / "smoke_2brands" / "experiment.yaml"
        lib_data = library.root / "brands" / "data" / "B01" / "fill_rate_otif"

        def _fp(root: Path) -> dict[str, str]:
            import hashlib

            out: dict[str, str] = {}
            if not root.is_dir():
                return out
            for f in sorted(root.rglob("*")):
                if f.is_file():
                    out[f.relative_to(root).as_posix()] = hashlib.sha256(
                        f.read_bytes()
                    ).hexdigest()
            return out

        lib_data_before = _fp(lib_data)
        run_dir = run_experiment(path)
        after = sheet_path.read_bytes()
        self.assertEqual(before, after, "dry-run must not write library fact sheets")
        self.assertEqual(
            lib_data_before,
            _fp(lib_data),
            "dry-run must not create or change files under lab/library/brands/data/",
        )

        data_dir = run_dir / "data" / "B01" / "fill_rate_otif"
        self.assertTrue(
            data_dir.is_dir(),
            "dry-run with a library sheet should generate pack data under the run folder",
        )
        overview = data_dir / "RCA_Channel_Overview.csv"
        self.assertTrue(overview.is_file())
        with overview.open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        found = {r["channel"] for r in rows}
        self.assertEqual(
            found,
            lib_channels,
            f"expected library channels {lib_channels} in generated data, got {found}",
        )


class TestTalkOnlyDryRun(unittest.TestCase):
    def test_talk_only_problem_runs_dry(self):
        path = LAB_ROOT / "experiments" / "talk_only_smoke" / "experiment.yaml"
        cfg = load_experiment(path)
        self.assertEqual(cfg.problem, "talk_only_discovery")
        library = load_library()
        self.assertIsNone(library.problems["talk_only_discovery"].pack)

        run_dir = run_experiment(path)
        events = [
            json.loads(line)
            for line in (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        stages = {e["stage"] for e in events}
        self.assertNotIn("demo", stages)
        talk_notes = [
            e
            for e in events
            if e.get("role") == "system"
            and "talk-only" in (e.get("text") or "").lower()
        ]
        self.assertGreaterEqual(len(talk_notes), 1)
        # No pack data directory for talk-only
        self.assertFalse((run_dir / "data").exists())
        self.assertTrue((run_dir / "brands" / "B01" / "transcript.md").is_file())
        transcript = (run_dir / "brands" / "B01" / "transcript.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Talk-only", transcript)


class TestOldImportShims(unittest.TestCase):
    def test_old_modules_import_from_lab_cwd(self):
        """Shims must work when old scripts are started with cwd=lab/."""
        import subprocess

        script = r"""
import sys
from pathlib import Path

from synthetic_generator import generate_brand_dataset

sys.path.insert(0, str(Path("..") / "packages"))
from fillrate_kit import load_channel_overview, summarize_fill_vs_otif
from fybud_actions import build_brand_recommendations, render_recommendation_cards

sys.path.insert(0, str(Path("..") / "apps"))
from brand_hub import render_brand_hub

assert callable(generate_brand_dataset)
assert callable(load_channel_overview)
assert callable(summarize_fill_vs_otif)
assert callable(build_brand_recommendations)
assert callable(render_recommendation_cards)
assert callable(render_brand_hub)
print("ok")
"""
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(LAB_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"shim import failed from cwd=lab/\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertIn("ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
