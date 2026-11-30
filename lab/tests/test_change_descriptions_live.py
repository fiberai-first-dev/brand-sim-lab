"""Live change round: proposer describes the brand's ask, not a fixed template."""
from __future__ import annotations

import json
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
    feature_decline_sentence,
    load_experiment,
    partition_change_asks,
    select_changes,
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


ROI_ASK = (
    "For the Change Round, I'd like to propose the following:\n"
    "1) **Card Clarity**: Enhance the recommendation cards.\n"
    "- Add an estimated impact field, so we can gauge the ROI in rupees for each recommendation.\n"
    "- Include a concise action step to clarify what needs to be done.\n"
    "2) **Filters**: Introduce a filter to segment by SKU group on Monthly KPIs.\n"
)


class _ScriptedResponses(FakeResponses):
    """Description drafts come from ``drafts``; the brand ask is ``ask``."""

    def __init__(self, drafts: list[str], ask: str = BRAND_ASK):
        super().__init__()
        self.drafts = list(drafts)
        self.ask = ask

    def create(self, **kwargs):
        prompt = kwargs.get("input") or ""
        instructions = kwargs.get("instructions") or ""
        if "BRAND ASK" in prompt or "brand's own ask" in instructions.lower():
            self.description_prompts.append(prompt)
            text = self.drafts.pop(0) if self.drafts else ""
            return SimpleNamespace(output_text=text, usage=_Usage())
        if "You are the " in instructions and "fictional brand" in instructions.lower():
            if "React" in prompt or "as if they are live" in prompt:
                return SimpleNamespace(
                    output_text="The filter is clearer and this would help.",
                    usage=_Usage(),
                )
            return SimpleNamespace(output_text=self.ask, usage=_Usage())
        return SimpleNamespace(
            output_text="What presentation changes would help on your snapshot?",
            usage=_Usage(),
        )


def _live_session(tmp_path: Path, responses: FakeResponses, name: str) -> BrandSession:
    library = load_library()
    brand = next(b for b in library.roster.brands if b.id == "B01")
    experiment = load_experiment(LAB_ROOT / "experiments" / "smoke_2brands" / "experiment.yaml")
    experiment.run.mode = "live"
    experiment.conversation.change_rounds = 1
    experiment.conversation.stages = ["change_round"]
    run_dir = tmp_path / name
    run_dir.mkdir()
    session = BrandSession(
        run_id=name,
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
    return session


def _events(session: BrandSession) -> list[dict]:
    path = session.run_dir / "events.jsonl"
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_live_retries_once_then_declines_without_template(tmp_path):
    responses = _ScriptedResponses(["Accepted: filters.", "Accepted: card_clarity."])
    session = _live_session(tmp_path, responses, "desc_fail")
    session.stage_change_round()

    assert len(responses.description_prompts) == 2
    req = next(row for row in session.change_requests if row.get("type") == "change")
    assert req["accepted"] == []
    assert "filters" in req["declined"]
    assert "card_clarity" in req["declined"]
    assert req["descriptions"] == []
    spoken = [
        m["text"]
        for m in session.messages
        if m.get("role") == "proposer" and m.get("stage") == "change_round"
    ][-1]
    assert "applying your ask" not in spoken
    assert "while still showing" not in spoken
    assert concrete_change_sentence("card_clarity", SNAPSHOT) not in spoken
    assert concrete_change_sentence("filters", SNAPSHOT) not in spoken
    assert "could not be written" in spoken
    failed = [event for event in _events(session) if event.get("event") == "description_failed"]
    assert {event.get("change") for event in failed} == {"filters", "card_clarity"}


def test_live_description_retry_uses_the_second_draft(tmp_path):
    responses = _ScriptedResponses(["nope", DRAFTED])
    session = _live_session(tmp_path, responses, "desc_retry")
    session.stage_change_round()

    assert len(responses.description_prompts) == 2
    req = session.change_requests[0]
    sentences = " ".join(d["sentence"] for d in req["descriptions"])
    assert "last-30-days" in sentences
    assert "Stock Shortage at Warehouse" in sentences
    assert "applying your ask" not in sentences
    assert not any(event.get("event") == "description_failed" for event in _events(session))
    assert req["accepted"] == ["filters", "card_clarity"]


def test_roi_impact_is_a_feature_request_not_card_clarity():
    features, presentation = partition_change_asks(
        ROI_ASK, ["filters", "tab_order", "card_clarity", "export", "caveats"]
    )
    assert len(features) == 1
    assert "estimated impact" in features[0].lower()
    assert "roi in rupees" in features[0].lower()
    assert "estimated impact" not in presentation.lower()
    accepted, _declined = select_changes(presentation, ["filters", "card_clarity", "export"], 2)
    assert "filters" in accepted
    only_roi = "Please do card_clarity: add an estimated impact field (ROI in rupees)."
    features_only, left = partition_change_asks(only_roi, ["card_clarity"])
    assert features_only
    assert select_changes(left, ["card_clarity"], 2)[0] == []
    sentence = feature_decline_sentence(features[0])
    assert sentence.endswith(".")
    assert sentence.count(".") == 1


def test_live_new_capability_is_declined_and_queued(tmp_path):
    drafted = (
        "card_clarity: On the Recommendations tab, each card includes a concise "
        "action step next to lift 2.1%.\n"
        "filters: On the Monthly KPIs tab, an SKU-group filter sits above "
        "Avg accepted fill %: 92.4.\n"
    )
    responses = _ScriptedResponses([drafted], ask=ROI_ASK)
    session = _live_session(tmp_path, responses, "roi_ask")
    session.stage_change_round()

    assert responses.description_prompts
    assert "estimated impact" not in responses.description_prompts[0].lower()
    assert "roi in rupees" not in responses.description_prompts[0].lower()

    feature = next(row for row in session.change_requests if row.get("type") == "feature_request")
    change = next(row for row in session.change_requests if row.get("type") == "change")
    assert "estimated impact" in feature["request_text"].lower()
    assert feature["decision"] == "declined"
    assert feature["accepted"] == []
    assert feature["type"] == "feature_request"
    assert feature["described_change"] == feature_decline_sentence(feature["request_text"])
    assert feature["described_change"].count(".") == 1
    for desc in change["descriptions"]:
        assert "roi" not in desc["sentence"].lower()
        assert "estimated impact" not in desc["sentence"].lower()
    assert "filters" in change["accepted"]
    spoken = [
        m["text"]
        for m in session.messages
        if m.get("role") == "proposer" and m.get("stage") == "change_round"
    ][-1]
    assert feature["described_change"] in spoken
    assert "applying your ask" not in spoken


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
