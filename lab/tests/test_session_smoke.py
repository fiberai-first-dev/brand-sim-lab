"""Smoke: load smoke_2brands experiment and run a dry session for 2 brands."""
from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LAB_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from lab.core.session import load_experiment, run_experiment  # noqa: E402

LIBRARY_FACT_SHEETS = LAB_ROOT / "library" / "brands" / "fact_sheets"


def _fingerprint_dir(path: Path) -> dict[str, str]:
    """Map relative file paths → content sha256 (empty dir → {})."""
    out: dict[str, str] = {}
    if not path.is_dir():
        return out
    for f in sorted(path.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(path).as_posix()
        out[rel] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


class TestSessionSmoke(unittest.TestCase):
    def test_smoke_experiment_loads(self):
        path = LAB_ROOT / "experiments" / "smoke_2brands" / "experiment.yaml"
        cfg = load_experiment(path)
        self.assertEqual(cfg.name, "smoke_2brands")
        self.assertEqual(cfg.brand_ids(), ["B01", "B02"])
        self.assertEqual(cfg.run.mode, "dry-run")
        self.assertAlmostEqual(cfg.run.budget_usd, 0.10)
        self.assertEqual(
            cfg.active_stages(),
            ["context", "pitch", "qa", "demo", "change_round", "close"],
        )

    def test_smoke_dry_run(self):
        path = LAB_ROOT / "experiments" / "smoke_2brands" / "experiment.yaml"
        before = _fingerprint_dir(LIBRARY_FACT_SHEETS)
        run_dir = run_experiment(path)
        after = _fingerprint_dir(LIBRARY_FACT_SHEETS)

        self.assertEqual(
            before,
            after,
            "dry-run must not create, delete, or change files under "
            "lab/library/brands/fact_sheets/",
        )

        self.assertTrue((run_dir / "events.jsonl").is_file())
        self.assertTrue((run_dir / "close.json").is_file())
        self.assertTrue((run_dir / "usage.json").is_file())

        events = [
            json.loads(line)
            for line in (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertGreater(len(events), 0)
        required = {
            "run_id",
            "brand_id",
            "stage",
            "turn",
            "speaker",
            "role",
            "text",
            "model",
            "tokens",
            "cost_usd",
            "ts",
        }
        self.assertTrue(required.issubset(events[0].keys()))
        brands = {e["brand_id"] for e in events}
        self.assertEqual(brands, {"B01", "B02"})

        for bid, name in (("B01", "MasalaTrail"), ("B02", "GlowSutra")):
            self.assertTrue((run_dir / "brands" / bid / "transcript.md").is_file())
            self.assertTrue((run_dir / "brands" / bid / "close.json").is_file())
            self.assertTrue((run_dir / "transcripts" / f"{bid}_{name}.md").is_file())
            sheet = run_dir / "fact_sheets" / f"{bid}.yaml"
            self.assertTrue(sheet.is_file(), f"expected run fact sheet {sheet}")


    def test_dry_run_leaves_library_fact_sheets_unchanged(self):
        path = LAB_ROOT / "experiments" / "smoke_2brands" / "experiment.yaml"
        before = _fingerprint_dir(LIBRARY_FACT_SHEETS)
        run_experiment(path)
        after = _fingerprint_dir(LIBRARY_FACT_SHEETS)
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
