"""Live change round: proposer describes the brand's ask, not a fixed template."""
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
    EventLog,
    concrete_change_sentence,
    load_experiment,
)

SNAPSHOT = (
    "LAYOUT\n"
    "tabs: Monthly KPIs | Recommendations | Causes\n"
    "\n"
    "FIGURES\n"
    "metrics: Avg accepted fill %: 92.4; Channels: 4\n"
    "cards:\n"
    "insufficient_warehouse_stock — lift 2.1%\n"
)

BRAND_ASK = (
    "Please adjust filters to a last-30-days window on Monthly KPIs, and improve "
    "card_clarity on Recommendations by renaming insufficient_warehouse_stock to "
    "\"Stock Shortage at Warehouse\"."
)

DRAFTED = (
    "filters: On the Monthly KPIs tab, a last-30-days filter sits above the table "
    "that still shows Avg accepted fill %: 92.4.\n"
    "card_clarity: On the Recommendations tab, the card that showed "
    "insufficient_warehouse_stock is labelled \"Stock Shortage at Warehouse\" "
    "next to lift 2.1%.\n"
)


class _Usage:
    input_tokens = 8
    output_tokens = 20


class FakeResponses:
    def __init__(self):
        self.description_prompts: list[str] = []
        self.create_calls = 0

    def create(self, **kwargs):
        self.create_calls += 1
        prompt = kwargs.get("input") or ""
        instructions = kwargs.get("instructions") or ""
        if "BRAND ASK" in prompt or "brand's own ask" in instructions.lower():
            self.description_prompts.append(prompt)
            return SimpleNamespace(output_text=DRAFTED, usage=_Usage())
        if "You are the " in instructions and "fictional brand" in instructions.lower():
            # Brand ask + reaction
            if "React" in prompt or "as if they are live" in prompt:
                return SimpleNamespace(
                    output_text="The last-30-days filter is clearer and this would help.",
                    usage=_Usage(),
                )
            return SimpleNamespace(output_text=BRAND_ASK, usage=_Usage())
        return SimpleNamespace(
            output_text="What presentation changes would help on your snapshot?",
            usage=_Usage(),
        )

    def parse(self, **kwargs):
        # change_round_score structured parse
        return SimpleNamespace(
            output_parsed=SimpleNamespace(score=4),
            usage=_Usage(),
            status="completed",
        )


class FakeOpenAI:
    def __init__(self, responses: FakeResponses | None = None):
        self.responses = responses or FakeResponses()


def test_live_descriptions_use_brand_ask_not_template(tmp_path):
    library = load_library()
    brand = next(b for b in library.roster.brands if b.id == "B01")
    experiment = load_experiment(LAB_ROOT / "experiments" / "smoke_2brands" / "experiment.yaml")
    experiment.run.mode = "live"
    experiment.conversation.change_rounds = 1
    experiment.conversation.stages = ["change_round"]
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    responses = FakeResponses()
    session = BrandSession(
        run_id="live_desc",
        run_dir=run_dir,
        brand=brand,
        problem=library.problems["fill_rate_otif"],
        proposal=library.proposals["lean_action_engine_v1"],
        library=library,
        experiment=experiment,
        meter=BudgetMeter(1.0),
        events=EventLog(run_dir / "events.jsonl"),
        client=FakeOpenAI(responses),
    )
    session.messages.append(
        {"stage": "demo", "role": "system", "speaker": "lab", "text": SNAPSHOT}
    )
    session.stage_change_round()

    assert session.change_requests
    req = session.change_requests[0]
    assert responses.description_prompts, "proposer was not asked to draft descriptions"
    assert "last-30-days" in responses.description_prompts[0]
    assert "Stock Shortage at Warehouse" in responses.description_prompts[0] or (
        "insufficient_warehouse_stock" in responses.description_prompts[0]
    )

    sentences = " ".join(d["sentence"] for d in req["descriptions"])
    template = concrete_change_sentence("card_clarity", SNAPSHOT)
    assert "each card states the cause next to" not in sentences
    assert template not in sentences
    assert "last-30-days" in sentences
    assert "Stock Shortage at Warehouse" in sentences
    assert "92.4" in sentences or "2.1" in sentences
    assert all(d.get("ask") == BRAND_ASK for d in req["descriptions"])


def test_dry_run_still_uses_template(tmp_path):
    library = load_library()
    brand = next(b for b in library.roster.brands if b.id == "B01")
    experiment = load_experiment(LAB_ROOT / "experiments" / "smoke_2brands" / "experiment.yaml")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    session = BrandSession(
        run_id="dry_desc",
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
    session.messages.append(
        {"stage": "demo", "role": "system", "speaker": "lab", "text": SNAPSHOT}
    )
    session.stage_change_round()
    req = session.change_requests[0]
    for desc in req["descriptions"]:
        assert desc["sentence"] == concrete_change_sentence(desc["change"], SNAPSHOT)
