"""Proposer prompts carry the honesty rule, and invented prices are flagged."""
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
    PROPOSER_HONESTY_RULE,
    BrandSession,
    EventLog,
    change_description_prompts,
    invented_currency_amounts,
    load_experiment,
    proposal_source_text,
)

PROPOSAL_PATH = LAB_ROOT / "library" / "proposals" / "lean_action_engine_v1.yaml"


def _proposal_text() -> str:
    return PROPOSAL_PATH.read_text(encoding="utf-8")


def _session(tmp_path: Path, *, problem: str = "talk_only_discovery") -> BrandSession:
    library = load_library()
    brand = next(b for b in library.roster.brands if b.id == "B01")
    experiment = load_experiment(LAB_ROOT / "experiments" / "talk_only_smoke" / "experiment.yaml")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    return BrandSession(
        run_id="honesty",
        run_dir=run_dir,
        brand=brand,
        problem=library.problems[problem],
        proposal=library.proposals["lean_action_engine_v1"],
        library=library,
        experiment=experiment,
        meter=BudgetMeter(0.1),
        events=EventLog(run_dir / "events.jsonl"),
        client=None,
    )


def test_flags_prices_the_live_run_invented():
    flags = invented_currency_amounts(
        'The pilot is $3,500/month, or start with a $1,500 pilot.',
        _proposal_text(),
    )
    joined = " ".join(flags)
    assert "3,500" in joined
    assert "1,500" in joined


def test_currency_written_in_the_proposal_is_allowed():
    flags = invented_currency_amounts(
        "The proposal lists $1,500/month.",
        "pitch: Standard is $1,500/month.\n",
    )
    assert flags == []


def test_non_prices_are_not_flagged():
    flags = invented_currency_amounts(
        "Pilot for 30 days. Top 3 fixes. No tickets.",
        _proposal_text(),
    )
    assert flags == []


def test_rupee_amount_absent_from_the_proposal_is_flagged():
    flags = invented_currency_amounts("The fee is ₹1,800/month.", _proposal_text())
    assert any("1,800" in item or "1800" in item for item in flags)


def test_every_proposer_prompt_includes_the_honesty_rule(tmp_path, monkeypatch):
    session = _session(tmp_path)
    seen: list[tuple[str, str, str, bool]] = []
    real = BrandSession._fybud_reply

    def spy(self, *, stage, prompt, instructions, proposer=False):
        seen.append((stage, prompt, instructions, proposer))
        return real(
            self,
            stage=stage,
            prompt=prompt,
            instructions=instructions,
            proposer=proposer,
        )

    monkeypatch.setattr(BrandSession, "_fybud_reply", spy)
    session.stage_context()
    session.stage_pitch()
    session.stage_qa()
    session.stage_demo()
    session.stage_change_round()
    session.stage_close()

    proposer_stages = {stage for stage, _p, _i, proposer in seen if proposer}
    assert proposer_stages >= {"pitch", "qa", "demo", "change_round", "close"}
    for stage, prompt, instructions, proposer in seen:
        if not proposer:
            continue
        assert PROPOSER_HONESTY_RULE in prompt, stage
        assert PROPOSER_HONESTY_RULE in instructions, stage
        assert "questions for the brand" in instructions
    context_calls = [row for row in seen if row[0] == "context"]
    assert context_calls
    assert all(not row[3] for row in context_calls)

    desc_prompt, desc_instructions = change_description_prompts(
        accepted=["filters"],
        declined=["export"],
        snapshot="LAYOUT\ntabs: Monthly KPIs\n\nFIGURES\nmetrics: Fill: 92.4\n",
        brand_text="Please change filters.",
        max_per_round=2,
    )
    assert PROPOSER_HONESTY_RULE in desc_prompt
    assert PROPOSER_HONESTY_RULE in desc_instructions


def test_session_flags_invented_currency_on_the_proposer_reply(tmp_path, monkeypatch):
    session = _session(tmp_path)
    monkeypatch.setattr(
        session,
        "_canned_fybud",
        lambda *, stage: "We can start at $3,500/month, or a $1,500 pilot.",
    )
    session.stage_pitch()
    flags = [m for m in session.messages if "HONESTY FLAG" in m["text"]]
    assert flags, "invented prices were not flagged"
    text = flags[0]["text"]
    assert "3,500" in text
    assert "1,500" in text
    assert flags[0]["role"] == "system"


def test_clean_proposer_reply_is_not_flagged(tmp_path):
    session = _session(tmp_path)
    session.stage_pitch()
    flags = [m for m in session.messages if "HONESTY FLAG" in m["text"]]
    assert flags == []
    # The loaded proposal file is what the check compares against.
    assert "3,500" not in proposal_source_text(session.proposal, session.library)
