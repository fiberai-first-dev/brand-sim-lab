"""Change round stays inside max_per_round and describes the brand's snapshot."""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LAB_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lab.core.library import load_library  # noqa: E402
from lab.core.llm import BudgetMeter  # noqa: E402
from lab.core.session import (  # noqa: E402
    BrandSession,
    EventLog,
    load_experiment,
    select_changes,
)

SNAPSHOT = (
    "LAYOUT\n"
    "tabs: Monthly KPIs | Recommendations\n"
    "\n"
    "FIGURES\n"
    "metrics: Avg accepted fill %: 92.4\n"
)


def test_select_changes_never_exceeds_max_per_round():
    allowed = ["filters", "tab_order", "card_clarity", "export", "caveats"]
    ask = "Please change filters, tab_order, and card_clarity."
    accepted, declined = select_changes(ask, allowed, 2)
    assert accepted == ["filters", "tab_order"]
    assert declined == ["card_clarity"]
    assert len(accepted) <= 2


def test_change_round_describes_snapshot_and_scores_separately(tmp_path):
    library = load_library()
    proposal = library.proposals["lean_action_engine_v1"]
    assert proposal.change_policy.max_per_round == 2
    brand = next(b for b in library.roster.brands if b.id == "B01")
    experiment = load_experiment(LAB_ROOT / "experiments" / "smoke_2brands" / "experiment.yaml")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    session = BrandSession(
        run_id="change_round",
        run_dir=run_dir,
        brand=brand,
        problem=library.problems["fill_rate_otif"],
        proposal=proposal,
        library=library,
        experiment=experiment,
        meter=BudgetMeter(0.1),
        events=EventLog(run_dir / "events.jsonl"),
        client=None,
    )
    session.messages.append(
        {"stage": "demo", "role": "system", "speaker": "lab", "text": SNAPSHOT}
    )
    session.stage_change_round()
    session.stage_close()

    assert session.change_requests
    request = session.change_requests[0]
    assert len(request["accepted"]) == proposal.change_policy.max_per_round
    assert len(request["accepted"]) == 2
    assert len(request["declined"]) == 3
    assert "Accepted:" not in request["described_change"]
    assert not request["described_as"].startswith("Accepted")
    assert len(request["descriptions"]) == 2
    for desc in request["descriptions"]:
        sentence = desc["sentence"]
        assert "Monthly KPIs" in sentence or "Recommendations" in sentence
        assert "92.4" in sentence
        assert "tab" in sentence.lower()
    proposer_lines = [
        m["text"]
        for m in session.messages
        if m.get("stage") == "change_round" and m.get("role") == "proposer"
    ]
    assert proposer_lines
    assert all(not text.startswith("Accepted:") for text in proposer_lines)

    close = session.close_payload
    assert close is not None
    assert close["change_round_score"] == 4
    assert close["answers"]["pilot_score"] == 3
    assert close["answers"]["commit_time_and_data"] == "conditional"
    assert close["answers"]["raw_text"]
    assert close["change_round_score"] != close["answers"]["pilot_score"]
    assert "change_round_score" not in close["answers"]
