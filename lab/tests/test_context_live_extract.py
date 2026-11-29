"""Live context extraction must use brand words, never roster hints."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
LAB_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from lab.core.library import FactSheet, load_library  # noqa: E402
from lab.core.llm import BudgetMeter  # noqa: E402
from lab.core.session import (  # noqa: E402
    DERIVED_SLOTS,
    EXTRACT_MAX_OUTPUT,
    BrandSession,
    EventLog,
    SlotExtraction,
    SlotValue,
    _askable_slots,
    _derive_slots,
    _evidence_supports_value,
    _load_fact_sheet,
    _midpoint_for_slot,
    _private_realism_block,
    _run_fact_sheet_path,
    _stated_facts_block,
    _validate_extraction,
    _validate_slot_value,
    load_experiment,
)

BRAND_REPLY = (
    "We sell mainly on Blinkit and Amazon — those two matter most for us right now. "
    "Demand is a bit swingy around campaigns. We reorder weekly from our suppliers."
)
BRAND_QUOTE = "We sell mainly on Blinkit and Amazon"


class _Usage:
    input_tokens = 12
    output_tokens = 24


def _null_item(slot: str) -> SlotValue:
    return SlotValue(
        slot=slot,
        value_text=None,
        value_list=None,
        value_number=None,
        evidence=None,
    )


def _channels_extraction(slot_names: list[str] | None = None) -> SlotExtraction:
    names = slot_names or list(_askable_slots([
        "channels",
        "sku_mix",
        "sku_count",
        "warehouses",
        "lead_time_days",
        "replenishment_cycle_days",
        "demand_volatility",
        "primary_pain",
    ]))
    items = [_null_item(s) for s in names]
    for i, s in enumerate(names):
        if s == "channels":
            items[i] = SlotValue(
                slot="channels",
                value_text=None,
                value_list=["Blinkit", "Amazon"],
                value_number=None,
                evidence=BRAND_QUOTE,
            )
    return SlotExtraction(items=items)


WEBSITE_BRAND_REPLY = "We sell on our website, Amazon and Flipkart"


def _website_channels_extraction(slot_names: list[str] | None = None) -> SlotExtraction:
    names = slot_names or list(
        _askable_slots(
            [
                "channels",
                "sku_mix",
                "sku_count",
                "warehouses",
                "lead_time_days",
                "replenishment_cycle_days",
                "demand_volatility",
                "primary_pain",
            ]
        )
    )
    items = [_null_item(s) for s in names]
    for i, s in enumerate(names):
        if s == "channels":
            items[i] = SlotValue(
                slot="channels",
                value_text=None,
                value_list=["our website", "Amazon", "Flipkart"],
                value_number=None,
                evidence=WEBSITE_BRAND_REPLY,
            )
    return SlotExtraction(items=items)


class FakeResponses:
    """Minimal stand-in for client.responses (create + parse)."""

    def __init__(
        self,
        brand_text: str = BRAND_REPLY,
        *,
        extraction: SlotExtraction | None = None,
    ):
        self.create_calls = 0
        self.parse_calls = 0
        self.last_brand_prompt = ""
        self.last_brand_instructions = ""
        self.brand_instructions: list[str] = []
        self.last_parse_format = None
        self.last_parse_input = ""
        self.parse_max_outputs: list[int] = []
        self.parse_reasoning: list[object] = []
        self.brand_text = brand_text
        self.extraction = extraction

    def create(self, **kwargs):
        self.create_calls += 1
        instructions = kwargs.get("instructions") or ""
        if "PRIVATE REALISM GUARDRAILS" in instructions or (
            "You are the " in instructions and "fictional brand" in instructions.lower()
        ):
            self.last_brand_prompt = kwargs.get("input") or ""
            self.last_brand_instructions = instructions
            self.brand_instructions.append(instructions)
            return SimpleNamespace(output_text=self.brand_text, usage=_Usage())
        text = (
            "Which channels do you sell on, and which matter most? "
            "What's the biggest operational pain right now?"
        )
        return SimpleNamespace(output_text=text, usage=_Usage())

    def parse(self, **kwargs):
        self.parse_calls += 1
        self.last_parse_format = kwargs.get("text_format")
        self.last_parse_input = kwargs.get("input") or ""
        self.parse_max_outputs.append(kwargs.get("max_output_tokens"))
        self.parse_reasoning.append(kwargs.get("reasoning"))
        # Extractor must only see brand replies, never FyBud questions.
        self_assert_brand_only = self.last_parse_input
        assert "Which channels do you sell on" not in self_assert_brand_only
        parsed = self.extraction if self.extraction is not None else _channels_extraction()
        return SimpleNamespace(
            output_parsed=parsed,
            usage=_Usage(),
            status="completed",
        )


class FlakyThenOkParse(FakeResponses):
    """Fails once with EOF, then succeeds — exercises retry + doubled budget."""

    def parse(self, **kwargs):
        self.parse_calls += 1
        self.parse_max_outputs.append(kwargs.get("max_output_tokens"))
        self.parse_reasoning.append(kwargs.get("reasoning"))
        self.last_parse_input = kwargs.get("input") or ""
        if self.parse_calls == 1:
            raise RuntimeError("EOF while parsing a string at line 1 column 1200 (json_invalid)")
        return SimpleNamespace(
            output_parsed=_channels_extraction(),
            usage=_Usage(),
            status="completed",
        )


class AlwaysFailParse(FakeResponses):
    """Fails every parse — session must continue with nulls + extraction_failed."""

    def parse(self, **kwargs):
        self.parse_calls += 1
        self.parse_max_outputs.append(kwargs.get("max_output_tokens"))
        self.parse_reasoning.append(kwargs.get("reasoning"))
        raise RuntimeError("EOF while parsing a string at line 1 column 1200 (json_invalid)")


class FakeOpenAI:
    def __init__(self, responses: FakeResponses | None = None):
        self.responses = responses or FakeResponses()


def _make_live_session(
    *,
    brand_id: str = "B01",
    client: FakeOpenAI | None = None,
    preseed: FactSheet | None = None,
):
    library = load_library()
    brand = next(b for b in library.roster.brands if b.id == brand_id)
    exp_path = LAB_ROOT / "experiments" / "smoke_2brands" / "experiment.yaml"
    experiment = load_experiment(exp_path)
    experiment.run.mode = "live"
    experiment.conversation.stages = ["context"]
    experiment.conversation.qa_turns = 0
    experiment.conversation.demo = False
    experiment.conversation.change_rounds = 0
    experiment.conversation.close = False

    tmp = tempfile.TemporaryDirectory()
    tmp_path = Path(tmp.name)
    tmp_lib = tmp_path / "library"
    sheets_dir = tmp_lib / "brands" / "fact_sheets"
    sheets_dir.mkdir(parents=True)
    library = library.model_copy(update={"root": tmp_lib})

    if preseed is not None:
        path = sheets_dir / f"{brand_id}.yaml"
        path.write_text(
            yaml.safe_dump(preseed.model_dump(mode="json"), sort_keys=False),
            encoding="utf-8",
        )

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    client = client or FakeOpenAI()
    session = BrandSession(
        run_id="test_live_context",
        run_dir=run_dir,
        brand=brand,
        problem=library.problems["fill_rate_otif"],
        proposal=library.proposals["lean_action_engine_v1"],
        library=library,
        experiment=experiment,
        meter=BudgetMeter(cap_usd=5.0),
        events=EventLog(run_dir / "events.jsonl"),
        client=client,
    )
    return tmp, brand, client, run_dir, library, session


def _run_live_context(brand_id: str = "B01", client: FakeOpenAI | None = None):
    tmp, brand, client, run_dir, library, session = _make_live_session(
        brand_id=brand_id, client=client
    )
    session.stage_context()
    sheet_path = library.root / "brands" / "fact_sheets" / f"{brand_id}.yaml"
    sheet = _load_fact_sheet(sheet_path, brand_id)
    return tmp, brand, client, run_dir, sheet_path, sheet


class TestLiveContextExtract(unittest.TestCase):
    def test_channels_come_from_brand_not_hints(self):
        library = load_library()
        brand = next(b for b in library.roster.brands if b.id == "B01")
        hint_channels = brand.slots.channels.candidates[: brand.slots.channels.min or 2]
        self.assertEqual(hint_channels, ["Shopify", "Blinkit"])

        tmp, brand, client, run_dir, sheet_path, sheet = _run_live_context("B01")
        try:
            self.assertGreaterEqual(client.responses.create_calls, 2)
            self.assertGreaterEqual(client.responses.parse_calls, 1)
            self.assertIs(client.responses.last_parse_format, SlotExtraction)
            self.assertEqual(client.responses.parse_max_outputs[0], EXTRACT_MAX_OUTPUT)
            self.assertEqual(
                client.responses.parse_reasoning[0], {"effort": "minimal"}
            )

            self.assertTrue(sheet_path.is_file())
            assert sheet is not None
            channels = sheet.slots.get("channels")
            self.assertEqual(set(channels), {"Blinkit", "Amazon"})
            self.assertNotEqual(channels, hint_channels)
            self.assertNotIn("Shopify", channels)
            self.assertIn("Blinkit", sheet.evidence.get("channels", ""))
            self.assertIn("channels", sheet.locked_slots)
            self.assertFalse(_run_fact_sheet_path(run_dir, "B01").is_file())
        finally:
            tmp.cleanup()

    def test_saved_sheet_uses_brand_words(self):
        tmp, _brand, _client, _run_dir, sheet_path, sheet = _run_live_context("B01")
        try:
            self.assertTrue(sheet_path.is_file())
            assert sheet is not None
            self.assertEqual(set(sheet.slots["channels"]), {"Blinkit", "Amazon"})
            quote = sheet.evidence.get("channels", "")
            # Evidence is the full sentence, never a fixed-width cut.
            self.assertEqual(
                quote,
                "We sell mainly on Blinkit and Amazon — those two matter most for us right now.",
            )
            self.assertIn(quote, BRAND_REPLY)
            self.assertNotEqual(quote, "(dry-run hint)")
            self.assertNotIn("Shopify", sheet.slots["channels"])
            self.assertIsInstance(sheet.source_turn_ids, dict)
            self.assertIn("channels", sheet.source_turn_ids)
            self.assertGreaterEqual(len(sheet.source_turn_ids["channels"]), 1)
        finally:
            tmp.cleanup()

    def test_extraction_retries_then_records_failure(self):
        # Path A: first parse EOF, retry with 2x budget succeeds
        flaky = FakeOpenAI(FlakyThenOkParse())
        tmp, _brand, client, _run_dir, _path, sheet = _run_live_context("B01", client=flaky)
        try:
            self.assertGreaterEqual(client.responses.parse_calls, 2)
            self.assertEqual(client.responses.parse_max_outputs[0], EXTRACT_MAX_OUTPUT)
            self.assertEqual(client.responses.parse_max_outputs[1], EXTRACT_MAX_OUTPUT * 2)
            assert sheet is not None
            self.assertEqual(set(sheet.slots["channels"]), {"Blinkit", "Amazon"})
        finally:
            tmp.cleanup()

        # Path B: both attempts fail — continue with nulls + extraction_failed event
        failing = FakeOpenAI(AlwaysFailParse())
        tmp, _brand, client, run_dir, path, sheet = _run_live_context("B01", client=failing)
        try:
            # Initial extract retries once; follow-up extract may retry again.
            self.assertGreaterEqual(client.responses.parse_calls, 2)
            self.assertEqual(client.responses.parse_max_outputs[0], EXTRACT_MAX_OUTPUT)
            self.assertEqual(client.responses.parse_max_outputs[1], EXTRACT_MAX_OUTPUT * 2)
            events = [
                __import__("json").loads(line)
                for line in (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            fail_events = [e for e in events if "extraction_failed" in (e.get("text") or "")]
            self.assertGreaterEqual(len(fail_events), 1)
            assert sheet is not None
            # Askable extract failed → channels stay null (derived slots may still fill)
            self.assertTrue(sheet.slots.get("channels") in (None, "", []))
            self.assertTrue(path.is_file())  # session continued and still wrote a sheet
        finally:
            tmp.cleanup()

    def test_derived_slots_from_brand_prose(self):
        library = load_library()
        brand = next(b for b in library.roster.brands if b.id == "B01")
        # Unit-level: derivation maps swingy→medium volatility, weekly→7 days (clamped)
        vals, ev = _derive_slots(
            brand,
            BRAND_REPLY,
            ["demand_volatility", "replenishment_cycle_days"],
        )
        self.assertIsNotNone(vals["demand_volatility"])
        self.assertIsNotNone(vals["replenishment_cycle_days"])
        lo, hi = brand.slots.demand_volatility.min, brand.slots.demand_volatility.max
        self.assertGreaterEqual(vals["demand_volatility"], lo)
        self.assertLessEqual(vals["demand_volatility"], hi)
        self.assertTrue(ev["demand_volatility"].startswith("derived from:"))
        self.assertTrue(ev["replenishment_cycle_days"].startswith("derived from:"))
        rlo = int(brand.slots.replenishment_cycle_days.min)
        rhi = int(brand.slots.replenishment_cycle_days.max)
        self.assertGreaterEqual(vals["replenishment_cycle_days"], rlo)
        self.assertLessEqual(vals["replenishment_cycle_days"], rhi)

        # End-to-end: derived slots filled without being asked (not in open questions)
        for derived in DERIVED_SLOTS:
            self.assertNotIn(derived, _askable_slots(list(DERIVED_SLOTS) + ["channels"]))

        tmp, brand, client, run_dir, _path, sheet = _run_live_context("B01")
        try:
            assert sheet is not None
            # FyBud prompts must not ask derived slot open questions
            events = [
                __import__("json").loads(line)
                for line in (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            fybud_texts = " ".join(
                e["text"] for e in events if e.get("speaker") == "FyBud"
            ).lower()
            self.assertNotIn("demand volatility", fybud_texts)
            self.assertNotIn("replenishment cycle", fybud_texts)

            self.assertIsNotNone(sheet.slots.get("demand_volatility"))
            self.assertIsNotNone(sheet.slots.get("replenishment_cycle_days"))
            self.assertTrue(
                sheet.evidence["demand_volatility"].startswith("derived from:")
            )
            self.assertTrue(
                sheet.evidence["replenishment_cycle_days"].startswith("derived from:")
            )
            self.assertIn("demand_volatility", sheet.locked_slots)
            self.assertIn("replenishment_cycle_days", sheet.locked_slots)
        finally:
            tmp.cleanup()

    def test_filled_slots_stay_locked_across_runs(self):
        library = load_library()
        brand = next(b for b in library.roster.brands if b.id == "B01")
        preseed = FactSheet(
            brand_id="B01",
            slots={
                "channels": ["Shopify", "Zepto"],  # deliberately NOT Blinkit/Amazon
                "sku_mix": None,
                "sku_count": None,
                "warehouses": None,
                "lead_time_days": None,
                "replenishment_cycle_days": None,
                "demand_volatility": None,
                "primary_pain": None,
            },
            evidence={"channels": "prior locked quote"},
            locked_slots=["channels"],
            source_turn_ids={"channels": ["prior_run:B01:2"]},
            locked=False,
        )
        # Fake client would extract Blinkit/Amazon — must not overwrite locked channels
        tmp, brand, client, run_dir, library, session = _make_live_session(
            brand_id="B01",
            client=FakeOpenAI(FakeResponses()),
            preseed=preseed,
        )
        try:
            self.assertEqual(session.sheet.slots["channels"], ["Shopify", "Zepto"])
            session.stage_context()
            sheet = _load_fact_sheet(
                library.root / "brands" / "fact_sheets" / "B01.yaml", "B01"
            )
            assert sheet is not None
            self.assertEqual(sheet.slots["channels"], ["Shopify", "Zepto"])
            self.assertEqual(sheet.evidence["channels"], "prior locked quote")
            self.assertIn("channels", sheet.locked_slots)
            # Extractor may have run for other null slots, but channels stay put
            self.assertNotEqual(set(sheet.slots["channels"]), {"Blinkit", "Amazon"})
            # Prior per-slot turn ids are kept, not overwritten
            self.assertEqual(sheet.source_turn_ids["channels"], ["prior_run:B01:2"])
        finally:
            tmp.cleanup()

    def test_website_amazon_flipkart_channels(self):
        """Brand said website + Amazon + Flipkart → keep Website (new) + matched."""
        library = load_library()
        brand = next(b for b in library.roster.brands if b.id == "B01")
        self.assertNotIn("Website", brand.slots.channels.candidates)

        # Unit: synonym + ≤2 new values
        normalized, err, new_vals = _validate_slot_value(
            brand, "channels", ["our website", "Amazon", "Flipkart"]
        )
        self.assertIsNone(err)
        self.assertEqual(normalized, ["Website", "Amazon", "Flipkart"])
        self.assertEqual(new_vals, ["Website"])

        responses = FakeResponses(
            brand_text=WEBSITE_BRAND_REPLY,
            extraction=_website_channels_extraction(),
        )
        tmp, _brand, client, _run_dir, sheet_path, sheet = _run_live_context(
            "B01", client=FakeOpenAI(responses)
        )
        try:
            assert sheet is not None
            self.assertEqual(sheet.slots["channels"], ["Website", "Amazon", "Flipkart"])
            ev = sheet.evidence.get("channels", "")
            self.assertEqual(ev, f"{WEBSITE_BRAND_REPLY} [new: Website]")
            self.assertIn("channels", sheet.locked_slots)
            self.assertTrue(sheet_path.is_file())
        finally:
            tmp.cleanup()

    def test_brand_turns_get_stated_facts(self):
        """Later brand turns must see locked slots + earlier replies from this run."""
        preseed = FactSheet(
            brand_id="B01",
            slots={
                "channels": None,
                "sku_mix": None,
                "sku_count": None,
                "warehouses": 3,
                "lead_time_days": None,
                "replenishment_cycle_days": None,
                "demand_volatility": None,
                "primary_pain": None,
            },
            evidence={"warehouses": "We operate three warehouses."},
            locked_slots=["warehouses"],
            locked=False,
        )
        responses = FakeResponses()
        tmp, _brand, client, _run_dir, library, session = _make_live_session(
            brand_id="B01",
            client=FakeOpenAI(responses),
            preseed=preseed,
        )
        try:
            session.stage_context()
            # At least the second brand turn (if any) or every brand turn after
            # the first reply should see the stated-facts framing.
            self.assertGreaterEqual(len(responses.brand_instructions), 1)
            later = responses.brand_instructions[1:] or responses.brand_instructions
            joined = "\n".join(later)
            self.assertIn("never contradict them", joined.lower())
            self.assertIn("warehouses", joined.lower())
            self.assertIn("3", joined)
            # After the first brand reply, earlier answers are also injected.
            if len(responses.brand_instructions) >= 2:
                self.assertIn(BRAND_REPLY, responses.brand_instructions[1])
            block = _stated_facts_block(
                preseed,
                run_slot_answers={},
                earlier_brand_replies=[BRAND_REPLY],
            )
            self.assertIn("Facts you have already stated", block)
            self.assertIn("warehouses: 3", block)
            self.assertIn(BRAND_REPLY, block)
        finally:
            tmp.cleanup()

    def test_private_realism_hides_numeric_ranges(self):
        library = load_library()
        brand = next(b for b in library.roster.brands if b.id == "B01")
        block = _private_realism_block(
            brand, ["lead_time_days", "warehouses", "sku_count"]
        )
        self.assertIn("one typical number", block)
        self.assertNotIn(
            f"{brand.slots.lead_time_days.min:g}-{brand.slots.lead_time_days.max:g}",
            block,
        )
        self.assertNotIn(
            f"{brand.slots.warehouses.min:g}-{brand.slots.warehouses.max:g}",
            block,
        )
        # Brand agent instructions in a live run must also omit the bounds.
        responses = FakeResponses()
        tmp, _brand, client, _run_dir, _path, _sheet = _run_live_context(
            "B01", client=FakeOpenAI(responses)
        )
        try:
            joined = "\n".join(responses.brand_instructions)
            self.assertNotRegex(joined, r"lead time days\s+2-8")
            self.assertNotRegex(joined, r"warehouses\s+1-3")
            self.assertNotIn("2-8", joined)
            self.assertNotIn("1-3", joined)
        finally:
            tmp.cleanup()

    def test_numeric_range_defers_then_saves_midpoint(self):
        """Range answer → follow-up; still a range → midpoint, never the minimum."""
        library = load_library()
        brand = next(b for b in library.roster.brands if b.id == "B01")
        replies = "Lead time is around 2 to 8 days for most suppliers."
        items = [
            SlotValue(
                slot="lead_time_days",
                value_text=None,
                value_list=None,
                value_number=2.0,  # extractor wrongly picked the minimum
                evidence="Lead time is around 2 to 8 days",
            )
        ]
        extracted = SlotExtraction(items=items)

        values, evidence, still, range_pending = _validate_extraction(
            brand,
            ["lead_time_days"],
            extracted,
            brand_replies=replies,
            accept_range_midpoint=False,
        )
        self.assertIsNone(values["lead_time_days"])
        self.assertIn("lead_time_days", still)
        self.assertEqual(range_pending, ["lead_time_days"])
        self.assertNotIn("lead_time_days", evidence)

        values2, evidence2, still2, _ = _validate_extraction(
            brand,
            ["lead_time_days"],
            extracted,
            brand_replies=replies,
            accept_range_midpoint=True,
        )
        mid = _midpoint_for_slot(brand, "lead_time_days", 2, 8)
        self.assertEqual(mid, 5)
        self.assertEqual(values2["lead_time_days"], 5)
        self.assertNotEqual(values2["lead_time_days"], 2)  # never the minimum
        self.assertEqual(still2, [])
        self.assertIn("2 to 8", evidence2["lead_time_days"])
        self.assertTrue(
            _evidence_supports_value(
                brand,
                "lead_time_days",
                5,
                evidence2["lead_time_days"],
                range_source=(2.0, 8.0),
            )
        )

        # End-to-end: both interview + follow-up still echo the range → midpoint saved
        range_reply = (
            "We operate 1 to 3 warehouses depending on season. "
            "Lead time is around 2 to 8 days."
        )

        def _range_extraction(slot_names=None):
            names = slot_names or list(
                _askable_slots(
                    [
                        "channels",
                        "sku_mix",
                        "sku_count",
                        "warehouses",
                        "lead_time_days",
                        "primary_pain",
                    ]
                )
            )
            out = [_null_item(s) for s in names]
            for i, s in enumerate(names):
                if s == "warehouses":
                    out[i] = SlotValue(
                        slot="warehouses",
                        value_text=None,
                        value_list=None,
                        value_number=1.0,
                        evidence="We operate 1 to 3 warehouses",
                    )
                if s == "lead_time_days":
                    out[i] = SlotValue(
                        slot="lead_time_days",
                        value_text=None,
                        value_list=None,
                        value_number=2.0,
                        evidence="Lead time is around 2 to 8 days",
                    )
            return SlotExtraction(items=out)

        responses = FakeResponses(
            brand_text=range_reply, extraction=_range_extraction()
        )
        tmp, _brand, _client, _run_dir, _path, sheet = _run_live_context(
            "B01", client=FakeOpenAI(responses)
        )
        try:
            assert sheet is not None
            self.assertEqual(sheet.slots["warehouses"], 2)  # midpoint of 1–3
            self.assertEqual(sheet.slots["lead_time_days"], 5)  # midpoint of 2–8
            self.assertNotEqual(sheet.slots["warehouses"], 1)
            self.assertNotEqual(sheet.slots["lead_time_days"], 2)
            self.assertIn("1 to 3", sheet.evidence["warehouses"])
            self.assertIn("2 to 8", sheet.evidence["lead_time_days"])
        finally:
            tmp.cleanup()

    def test_evidence_must_support_value(self):
        """Mismatched evidence → treat as unstated (follow-up); matching evidence OK."""
        library = load_library()
        brand = next(b for b in library.roster.brands if b.id == "B01")

        # List slot: evidence missing the values
        bad_list = SlotExtraction(
            items=[
                SlotValue(
                    slot="channels",
                    value_text=None,
                    value_list=["Blinkit", "Amazon"],
                    value_number=None,
                    evidence="We manage about 40 SKUs right now",
                )
            ]
        )
        values, evidence, still, _ = _validate_extraction(
            brand,
            ["channels"],
            bad_list,
            brand_replies="We manage about 40 SKUs right now. Demand is steady.",
        )
        self.assertIsNone(values["channels"])
        self.assertIn("channels", still)
        self.assertNotIn("channels", evidence)

        # Numeric slot: evidence missing the number
        bad_num = SlotExtraction(
            items=[
                SlotValue(
                    slot="warehouses",
                    value_text=None,
                    value_list=None,
                    value_number=2.0,
                    evidence="We sell mainly on Amazon and Blinkit",
                )
            ]
        )
        values2, evidence2, still2, _ = _validate_extraction(
            brand,
            ["warehouses"],
            bad_num,
            brand_replies="We sell mainly on Amazon and Blinkit.",
        )
        self.assertIsNone(values2["warehouses"])
        self.assertIn("warehouses", still2)
        self.assertFalse(
            _evidence_supports_value(
                brand, "warehouses", 2, "We sell mainly on Amazon and Blinkit"
            )
        )

        # Matching evidence is accepted
        good = SlotExtraction(
            items=[
                SlotValue(
                    slot="warehouses",
                    value_text=None,
                    value_list=None,
                    value_number=2.0,
                    evidence="We operate out of 2 warehouses",
                )
            ]
        )
        values3, evidence3, still3, _ = _validate_extraction(
            brand,
            ["warehouses"],
            good,
            brand_replies="We operate out of 2 warehouses in the region.",
        )
        self.assertEqual(values3["warehouses"], 2)
        self.assertEqual(still3, [])
        self.assertIn("2", evidence3["warehouses"])


if __name__ == "__main__":
    unittest.main()
