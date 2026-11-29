"""Smoke checks for the v2 four-page webapp helpers."""
from __future__ import annotations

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

from lab.core.changes import merge_change_requests  # noqa: E402
from lab.webapp.experiment_io import (  # noqa: E402
    estimate_cost,
    read_experiment_dict,
    stage_label,
    write_experiment_yaml,
    zip_transcripts,
)


class TestWebappV2(unittest.TestCase):
    def test_stage_labels_are_teammate_friendly(self):
        self.assertEqual(stage_label("qa"), "Q&A")
        self.assertEqual(stage_label("change_round"), "Feedback")
        self.assertEqual(stage_label("context"), "Context")

    def test_write_and_estimate_experiment(self):
        cfg = read_experiment_dict()
        cfg["name"] = "wizard_unit_test"
        cfg["brands"] = {"ids": ["B01"]}
        cfg["run"]["mode"] = "dry-run"
        est = estimate_cost(cfg)
        self.assertIn("Practice", est)
        # Write into a temp folder by patching name under experiments — use temp via custom path
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "experiment.yaml"
            import yaml

            path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
            again = read_experiment_dict(path)
            self.assertEqual(again["name"], "wizard_unit_test")

    def test_write_experiment_yaml_roundtrip(self):
        cfg = {
            "name": "tmp_wizard_write",
            "brands": {"ids": ["B01"]},
            "problem": "talk_only_discovery",
            "proposal": "lean_action_engine_v1",
            "conversation": {
                "qa_turns": 1,
                "roles": ["Operations Lead"],
                "demo": False,
                "change_rounds": 0,
                "close": "commitment",
                "stages": ["context", "pitch", "qa", "close"],
            },
            "run": {
                "mode": "dry-run",
                "budget_usd": 0.05,
                "brand_model": "gpt-4o-mini",
                "interviewer_model": "gpt-5-mini",
                "seed": 1,
                "repeats": 1,
                "max_parallel": 1,
            },
        }
        path = write_experiment_yaml(cfg)
        self.assertTrue(path.is_file())
        self.assertEqual(path.parent.name, "tmp_wizard_write")
        # cleanup
        path.unlink(missing_ok=True)
        try:
            path.parent.rmdir()
        except OSError:
            pass

    def test_zip_transcripts_empty_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = zip_transcripts(Path(tmp))
            self.assertIsInstance(data, (bytes, bytearray))

    def test_changes_merge_runs(self):
        data = merge_change_requests(persist=False)
        self.assertIn("items", data)

    def test_jobs_lab_v2_command(self):
        from jobs import build_command

        cmd = build_command(
            "lab_v2",
            {"experiment_path": str(LAB_ROOT / "experiments" / "smoke_2brands" / "experiment.yaml")},
        )
        self.assertEqual(cmd[1:3], ["-m", "lab"])
        self.assertEqual(cmd[3], "run")


if __name__ == "__main__":
    unittest.main()
