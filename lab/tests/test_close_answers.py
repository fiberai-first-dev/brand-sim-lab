"""close.json parses structured commitment fields and keeps raw_text."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[2]
LAB_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lab.core.library import load_library  # noqa: E402
from lab.core.llm import BudgetMeter  # noqa: E402
from lab.core.session import (  # noqa: E402
    BrandSession,
    CloseAnswers,
    EventLog,
    dry_run_close_answers,
    load_experiment,
    parse_close_answers,
)


RAW = (
    "Pilot score 4/5. Yes — we can give 2 hours and share PO data next week. "
    "Fair price would be around ₹1,800/month. We refuse to share customer PII. "
    "Top objection: ERP disruption risk."
)


def test_parse_close_answers_fields():
    answers = parse_close_answers(RAW)
    assert answers["raw_text"] == RAW
    assert answers["pilot_score"] == 4
    assert answers["commit_time_and_data"] == "yes"
    assert answers["price_reaction"]
    assert answers.get("price_amount") and "1,800" in answers["price_amount"]
    assert answers["data_wont_share"] and "PII" in answers["data_wont_share"]
    assert answers["top_objection"] and "disruption" in answers["top_objection"].lower()


def test_parse_close_conditional_and_no():
    cond = parse_close_answers(
        "Score 2/5. Maybe we commit if the pilot is one channel only. "
        "No clear price. Objection: bandwidth."
    )
    assert cond["pilot_score"] == 2
    assert cond["commit_time_and_data"] == "conditional"

    no = parse_close_answers(
        "1 out of 5. No, we will not share time or data. Price: none. "
        "We refuse customer names. Objection: trust."
    )
    assert no["pilot_score"] == 1
    assert no["commit_time_and_data"] == "no"


def test_dry_run_close_answers_use_conditional():
    answers = dry_run_close_answers("ignored")
    assert answers["pilot_score"] == 3
    assert answers["commit_time_and_data"] == "conditional"
    assert "raw_text" in answers


class _Usage:
    input_tokens = 5
    output_tokens = 12


class FakeResponses:
    def create(self, **kwargs):
        instructions = kwargs.get("instructions") or ""
        if "You are the " in instructions:
            return SimpleNamespace(output_text=RAW, usage=_Usage())
        return SimpleNamespace(
            output_text="Commitment check:\n- pilot score\n- price",
            usage=_Usage(),
        )

    def parse(self, **kwargs):
        fmt = kwargs.get("text_format")
        if fmt is CloseAnswers:
            return SimpleNamespace(
                output_parsed=CloseAnswers(
                    pilot_score=4,
                    commit_time_and_data="yes",
                    price_reaction="around ₹1,800/month",
                    price_amount="₹1,800/month",
                    data_wont_share="customer PII",
                    top_objection="ERP disruption risk",
                ),
                usage=_Usage(),
                status="completed",
            )
        return SimpleNamespace(
            output_parsed=SimpleNamespace(score=4),
            usage=_Usage(),
            status="completed",
        )


class FakeOpenAI:
    def __init__(self):
        self.responses = FakeResponses()


def test_stage_close_writes_parsed_fields(tmp_path):
    library = load_library()
    brand = next(b for b in library.roster.brands if b.id == "B01")
    experiment = load_experiment(LAB_ROOT / "experiments" / "talk_only_smoke" / "experiment.yaml")
    experiment.run.mode = "live"
    experiment.conversation.stages = ["close"]
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    session = BrandSession(
        run_id="close_parse",
        run_dir=run_dir,
        brand=brand,
        problem=library.problems["talk_only_discovery"],
        proposal=library.proposals["lean_action_engine_v1"],
        library=library,
        experiment=experiment,
        meter=BudgetMeter(1.0),
        events=EventLog(run_dir / "events.jsonl"),
        client=FakeOpenAI(),
    )
    session.stage_close()
    answers = session.close_payload["answers"]
    assert answers["raw_text"] == RAW
    assert answers["pilot_score"] == 4
    assert answers["commit_time_and_data"] == "yes"
    assert answers["price_amount"] == "₹1,800/month"
    assert answers["data_wont_share"] == "customer PII"
    assert answers["top_objection"] == "ERP disruption risk"


def test_dry_run_stage_close_pilot_score(tmp_path):
    library = load_library()
    brand = next(b for b in library.roster.brands if b.id == "B01")
    experiment = load_experiment(LAB_ROOT / "experiments" / "talk_only_smoke" / "experiment.yaml")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    session = BrandSession(
        run_id="close_dry",
        run_dir=run_dir,
        brand=brand,
        problem=library.problems["talk_only_discovery"],
        proposal=library.proposals["lean_action_engine_v1"],
        library=library,
        experiment=experiment,
        meter=BudgetMeter(0.1),
        events=EventLog(run_dir / "events.jsonl"),
        client=None,
    )
    session.stage_close()
    assert session.close_payload["answers"]["pilot_score"] == 3
    assert session.close_payload["answers"]["commit_time_and_data"] == "conditional"
