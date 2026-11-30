"""Smoke: load smoke_2brands experiment and run a dry session for 2 brands."""
from __future__ import annotations

import hashlib
import json
import shutil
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

LIBRARY_ROOT = LAB_ROOT / "library"
LIBRARY_FACT_SHEETS = LIBRARY_ROOT / "brands" / "fact_sheets"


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


def _experiment_copy(tmp_path: Path, name: str) -> Path:
    """Copy an experiment yaml into tmp_path so the run folder is not lab/experiments."""
    src = LAB_ROOT / "experiments" / name / "experiment.yaml"
    dest = tmp_path / name / "experiment.yaml"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(src.read_bytes())
    return dest


def _isolated_library(tmp_path: Path, *, without_sheets: tuple[str, ...] = ()) -> Path:
    """Copy lab/library into tmp_path. Optionally drop named brand fact sheets.

    Dry-run pack data is written under the run folder, so brands/data is skipped
    to keep the copy small and avoid reading real pack CSVs.
    """
    dest = tmp_path / "library"
    shutil.copytree(
        LIBRARY_ROOT,
        dest,
        ignore=shutil.ignore_patterns("data"),
    )
    sheets = dest / "brands" / "fact_sheets"
    for bid in without_sheets:
        path = sheets / f"{bid}.yaml"
        if path.is_file():
            path.unlink()
    return dest


def _assert_run_is_temporary(tmp_path: Path, run_dir: Path) -> None:
    assert tmp_path in run_dir.parents
    assert LAB_ROOT / "experiments" not in run_dir.parents
    assert LAB_ROOT / "library" not in run_dir.parents


def test_smoke_dry_run(tmp_path):
    # Isolated library with B01/B02 sheets removed → always take the canned-sheet path.
    library_root = _isolated_library(tmp_path, without_sheets=("B01", "B02"))
    path = _experiment_copy(tmp_path, "smoke_2brands")
    real_before = _fingerprint_dir(LIBRARY_ROOT)
    tmp_sheets_before = _fingerprint_dir(library_root / "brands" / "fact_sheets")

    run_dir = run_experiment(path, library_root=library_root)

    _assert_run_is_temporary(tmp_path, run_dir)
    assert _fingerprint_dir(LIBRARY_ROOT) == real_before, (
        "dry-run must not create, delete, or change files under lab/library/"
    )
    assert _fingerprint_dir(library_root / "brands" / "fact_sheets") == tmp_sheets_before, (
        "dry-run must write canned sheets under the run folder, not the library copy"
    )
    assert not (library_root / "brands" / "fact_sheets" / "B01.yaml").exists()
    assert not (library_root / "brands" / "fact_sheets" / "B02.yaml").exists()

    assert (run_dir / "events.jsonl").is_file()
    assert (run_dir / "close.json").is_file()
    assert (run_dir / "usage.json").is_file()

    events = [
        json.loads(line)
        for line in (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(events) > 0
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
    assert required.issubset(events[0].keys())
    brands = {e["brand_id"] for e in events}
    assert brands == {"B01", "B02"}

    for bid, name in (("B01", "MasalaTrail"), ("B02", "GlowSutra")):
        assert (run_dir / "brands" / bid / "transcript.md").is_file()
        assert (run_dir / "brands" / bid / "close.json").is_file()
        assert (run_dir / "transcripts" / f"{bid}_{name}.md").is_file()
        sheet = run_dir / "fact_sheets" / f"{bid}.yaml"
        assert sheet.is_file(), f"expected canned run fact sheet {sheet}"
        counted = [
            e
            for e in events
            if e["brand_id"] == bid and e.get("stage") == "demo" and "snapshot_tokens" in e
        ]
        assert counted, f"missing snapshot token log for {bid}"
        assert 0 < counted[0]["snapshot_tokens"] <= 600


def test_dry_run_leaves_library_fact_sheets_unchanged(tmp_path):
    library_root = _isolated_library(tmp_path, without_sheets=("B01", "B02"))
    path = _experiment_copy(tmp_path, "smoke_2brands")
    before = _fingerprint_dir(LIBRARY_FACT_SHEETS)
    run_dir = run_experiment(path, library_root=library_root)
    after = _fingerprint_dir(LIBRARY_FACT_SHEETS)
    _assert_run_is_temporary(tmp_path, run_dir)
    assert before == after


if __name__ == "__main__":
    unittest.main()
