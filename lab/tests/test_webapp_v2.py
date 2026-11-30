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
    ExperimentExistsError,
    estimate_cost,
    experiment_exists,
    next_fresh_experiment_name,
    prefill_wizard_cfg,
    read_experiment_dict,
    stage_label,
    write_experiment_yaml,
    zip_transcripts,
)


class TestWebappV2(unittest.TestCase):
    def test_stage_labels_are_teammate_friendly(self):
        self.assertEqual(stage_label("qa"), "Questions and objections")
        self.assertEqual(stage_label("change_round"), "Requested tweaks")
        self.assertEqual(stage_label("context"), "Getting to know the brand")
        self.assertEqual(stage_label("close"), "Final verdict")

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


def _minimal_cfg(name: str) -> dict:
    return {
        "name": name,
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


def _use_tmp_experiments(monkeypatch, tmp_path: Path) -> None:
    import lab.webapp.experiment_io as experiment_io

    monkeypatch.setattr(experiment_io, "EXPERIMENTS", tmp_path)


def test_write_experiment_yaml_roundtrip(tmp_path, monkeypatch):
    _use_tmp_experiments(monkeypatch, tmp_path)
    path = write_experiment_yaml(_minimal_cfg("tmp_wizard_write"))
    assert path.is_file()
    assert path.parent.name == "tmp_wizard_write"
    assert tmp_path in path.parents
    assert LAB_ROOT / "experiments" not in path.parents


def test_wizard_never_overwrites_existing_experiment(tmp_path, monkeypatch):
    _use_tmp_experiments(monkeypatch, tmp_path)
    base = "tmp_no_overwrite"
    path1 = write_experiment_yaml(_minimal_cfg(base))
    original = path1.read_text(encoding="utf-8")
    assert experiment_exists(base)
    assert next_fresh_experiment_name(base) == f"{base}_2"

    try:
        write_experiment_yaml(_minimal_cfg(base))
        raised = False
    except ExperimentExistsError as exc:
        raised = True
        assert exc.name == base
        assert exc.suggested == f"{base}_2"
    assert raised
    assert path1.read_text(encoding="utf-8") == original

    path2 = write_experiment_yaml(_minimal_cfg(base), as_new_version=True)
    assert path2.parent.name == f"{base}_2"
    assert path1.is_file()
    assert path1 != path2
    assert tmp_path in path2.parents
    assert LAB_ROOT / "experiments" not in path2.parents

    prefilled = prefill_wizard_cfg(_minimal_cfg(base))
    assert prefilled["name"] == f"{base}_3"
    assert prefilled["problem"] == "talk_only_discovery"


if __name__ == "__main__":
    unittest.main()
