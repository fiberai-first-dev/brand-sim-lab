"""Real demo-app snapshots: B01 channels, demo prompt, token cap."""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LAB_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from lab.core.library import load_library  # noqa: E402
from lab.core.llm import BudgetMeter  # noqa: E402
from lab.core.session import BrandSession, EventLog, load_experiment  # noqa: E402
from lab.core.snapshot import (  # noqa: E402
    MAX_SNAPSHOT_TOKENS,
    capture_brand_snapshot,
    estimate_tokens,
)
from lab.packs import fill_rate as fill_rate_pack  # noqa: E402
from lab.packs.fill_rate import default_demo_app  # noqa: E402


def _fingerprint(root: Path) -> dict[str, str]:
    import hashlib

    out: dict[str, str] = {}
    if not root.is_dir():
        return out
    for f in sorted(root.rglob("*")):
        if f.is_file():
            out[f.relative_to(root).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def test_b01_snapshot_contains_fact_sheet_channels(tmp_path):
    library = load_library()
    channels = list(library.fact_sheets["B01"].slots["channels"])
    assert channels, "B01 fact sheet has no channels"
    brand = next(b for b in library.roster.brands if b.id == "B01")
    problem = library.problems["fill_rate_otif"]
    brand_dir = tmp_path / "B01" / "fill_rate_otif"
    fill_rate_pack.generate_data(brand, library.fact_sheets["B01"], problem, brand_dir)

    sheets_before = _fingerprint(library.root / "brands" / "fact_sheets")
    lib_data_before = _fingerprint(library.root / "brands" / "data")

    text, tokens = capture_brand_snapshot(default_demo_app(), brand_dir)

    assert _fingerprint(library.root / "brands" / "fact_sheets") == sheets_before
    assert _fingerprint(library.root / "brands" / "data") == lib_data_before
    assert tokens == estimate_tokens(text)
    assert tokens <= MAX_SNAPSHOT_TOKENS
    assert text.startswith("LAYOUT\n")
    assert "\nFIGURES\n" in text
    assert "Brand (selectbox)" not in text
    assert "Avg accepted fill %" in text
    assert "table:" in text, f"snapshot missed nested tables\n{text}"
    assert "Channel fill vs on-time" in text or "Monthly KPIs" in text
    for channel in channels:
        assert channel in text, f"snapshot missing fact-sheet channel {channel!r}\n{text}"


def test_demo_stage_prompt_includes_snapshot(tmp_path, monkeypatch):
    library = load_library()
    brand = next(b for b in library.roster.brands if b.id == "B01")
    experiment = load_experiment(LAB_ROOT / "experiments" / "smoke_2brands" / "experiment.yaml")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    session = BrandSession(
        run_id="snap_prompt",
        run_dir=run_dir,
        brand=brand,
        problem=library.problems["fill_rate_otif"],
        proposal=library.proposals["lean_action_engine_v1"],
        library=library,
        experiment=experiment,
        meter=BudgetMeter(0.1),
        events=EventLog(run_dir / "events.jsonl"),
        client=None,
    )
    prompts: list[str] = []
    real = BrandSession._fybud_reply

    def spy(self, *, stage, prompt, instructions, proposer=False):
        if stage == "demo":
            prompts.append(prompt)
        return real(
            self,
            stage=stage,
            prompt=prompt,
            instructions=instructions,
            proposer=proposer,
        )

    monkeypatch.setattr(BrandSession, "_fybud_reply", spy)
    sheets_before = (library.root / "brands" / "fact_sheets" / "B01.yaml").read_bytes()
    data_before = _fingerprint(library.root / "brands" / "data")

    session.stage_context()
    session.stage_demo()

    assert (library.root / "brands" / "fact_sheets" / "B01.yaml").read_bytes() == sheets_before
    assert _fingerprint(library.root / "brands" / "data") == data_before
    assert LAB_ROOT / "experiments" not in run_dir.parents

    assert prompts, "demo stage did not build a FyBud prompt"
    demo_events = [
        event
        for event in session.messages
        if event.get("stage") == "demo" and event.get("role") == "system"
    ]
    assert demo_events
    snapshot = demo_events[0]["text"]
    assert snapshot in prompts[0]
    assert "Invite a candid reaction to this snapshot." in prompts[0]
    assert "table:" in snapshot, f"demo snapshot missed nested tables\n{snapshot}"
    for channel in library.fact_sheets["B01"].slots["channels"]:
        assert channel in snapshot

    rows = [
        json.loads(line)
        for line in (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    logged = [row for row in rows if row.get("brand_id") == "B01" and "snapshot_tokens" in row]
    assert logged, "events.jsonl is missing snapshot_tokens for B01"
    assert logged[0]["snapshot_tokens"] == demo_events[0]["snapshot_tokens"]
    assert 0 < logged[0]["snapshot_tokens"] <= MAX_SNAPSHOT_TOKENS
