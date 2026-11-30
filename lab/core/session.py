"""Generic brand-conversation session engine.

Stages are switched on by experiment.yaml. Prompts are assembled from library
YAML only — this module must not embed problem-domain wording.
"""
from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .changes import PER_REQUEST_SCHEMA
from .library import (
    BrandEntry,
    CandidateSlot,
    FactSheet,
    Library,
    LibraryError,
    NumericSlot,
    ProblemSpec,
    ProposalSpec,
    load_library,
)
from .llm import BudgetMeter, live_call, live_parse
from lab.packs import get_pack
from lab.packs.base import ProblemPack

LAB_ROOT = Path(__file__).resolve().parents[1]
ALL_STAGES = ("context", "pitch", "qa", "demo", "change_round", "close")
MAX_CONTEXT_FYBUD_TURNS = 3

# Plain-language asks for the interviewer. No candidate lists or numeric ranges.
# Derived slots are never asked — they are inferred after the interview.
DERIVED_SLOTS = frozenset({"demand_volatility", "replenishment_cycle_days"})

SLOT_OPEN_QUESTIONS: dict[str, str] = {
    "channels": "Which channels do you sell on, and which matter most?",
    "sku_mix": "How would you describe your product mix — what kinds of SKUs matter most?",
    "sku_count": "Roughly how many SKUs do you actively manage?",
    "warehouses": "How many warehouses or fulfillment nodes do you operate from?",
    "lead_time_days": "What's a typical supplier or replenishment lead time in days?",
    "primary_pain": "What's the single biggest operational pain you're dealing with right now?",
}

EXTRACT_MAX_OUTPUT = 4000


class SlotValue(BaseModel):
    """One extracted slot — fixed shape for OpenAI strict structured output."""

    model_config = ConfigDict(extra="forbid")
    slot: str
    value_text: str | None
    value_list: list[str] | None
    value_number: float | None
    evidence: str | None


class SlotExtraction(BaseModel):
    """Structured pull from brand prose — one item per requested slot."""

    model_config = ConfigDict(extra="forbid")
    items: list[SlotValue]


class ChangeRoundScore(BaseModel):
    """1–5 score of the brand's reaction to described changes. Not the pilot score."""

    model_config = ConfigDict(extra="forbid")
    score: int


class CloseAnswers(BaseModel):
    """Structured close fields. ``raw_text`` is stored separately on the payload."""

    model_config = ConfigDict(extra="forbid")
    pilot_score: int
    commit_time_and_data: str
    price_reaction: str
    price_amount: str | None = None
    data_wont_share: str
    top_objection: str


class SessionError(Exception):
    """Plain-English failure while running or loading an experiment."""


# --- experiment.yaml --------------------------------------------------------


class BrandsRef(BaseModel):
    ids: list[str] = Field(default_factory=list)
    mix: str | None = None


class ConversationConfig(BaseModel):
    qa_turns: int = Field(default=4, ge=0)
    roles: list[str] = Field(default_factory=lambda: ["Operations Lead", "Finance Lead"])
    demo: bool = True
    change_rounds: int = Field(default=1, ge=0)
    close: str | bool | None = "commitment"
    stages: list[str] | None = None


class RunConfig(BaseModel):
    mode: str = "dry-run"
    budget_usd: float = Field(default=1.0, ge=0)
    brand_model: str = "gpt-4o-mini"
    interviewer_model: str = "gpt-5-mini"
    seed: int = 42
    repeats: int = Field(default=1, ge=1)
    max_parallel: int = Field(default=5, ge=1, le=5)


class ExperimentConfig(BaseModel):
    name: str
    brands: BrandsRef | list[str]
    problem: str
    proposal: str
    conversation: ConversationConfig = Field(default_factory=ConversationConfig)
    run: RunConfig = Field(default_factory=RunConfig)

    def brand_ids(self) -> list[str]:
        if isinstance(self.brands, list):
            return list(self.brands)
        return list(self.brands.ids)

    def active_stages(self) -> list[str]:
        if self.conversation.stages:
            unknown = [s for s in self.conversation.stages if s not in ALL_STAGES]
            if unknown:
                raise SessionError(
                    "experiment conversation.stages has unknown stage(s): "
                    + ", ".join(unknown)
                    + ". Allowed: "
                    + ", ".join(ALL_STAGES)
                )
            return list(self.conversation.stages)
        stages = ["context", "pitch", "qa"]
        if self.conversation.demo:
            stages.append("demo")
        if self.conversation.change_rounds > 0:
            stages.append("change_round")
        if self.conversation.close:
            stages.append("close")
        return stages


def load_experiment(path: Path) -> ExperimentConfig:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise SessionError(f"Could not read experiment file {path}: {e}") from e
    except yaml.YAMLError as e:
        raise SessionError(f"Could not parse experiment YAML {path}: {e}") from e
    if not isinstance(raw, dict):
        raise SessionError(f"{path} must be a YAML mapping")
    try:
        return ExperimentConfig.model_validate(raw)
    except ValidationError as e:
        parts = []
        for err in e.errors():
            loc = ".".join(str(x) for x in err.get("loc", ()))
            msg = err.get("msg", "invalid")
            if msg.startswith("Value error, "):
                msg = msg[len("Value error, ") :]
            parts.append(f"{loc}: {msg}" if loc else msg)
        raise SessionError(
            f"Invalid experiment file {path}: " + "; ".join(parts)
        ) from e


# --- event / artifact helpers -----------------------------------------------


class EventLog:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("", encoding="utf-8")

    def emit(self, event: dict[str, Any]) -> dict[str, Any]:
        row = dict(event)
        row.setdefault("ts", datetime.now(timezone.utc).isoformat())
        with self._lock:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_yaml(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(obj, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def _library_fact_sheet_path(library: Library, brand_id: str) -> Path:
    return library.root / "brands" / "fact_sheets" / f"{brand_id}.yaml"


def _run_fact_sheet_path(run_dir: Path, brand_id: str) -> Path:
    return run_dir / "fact_sheets" / f"{brand_id}.yaml"


def _load_fact_sheet(path: Path, brand_id: str) -> FactSheet | None:
    if not path.is_file():
        return None
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if "brand_id" not in raw:
        raw["brand_id"] = brand_id
    return FactSheet.model_validate(raw)


def _persist_fact_sheet(
    *,
    mode: str,
    library: Library,
    run_dir: Path,
    sheet: FactSheet,
) -> Path:
    """Live writes the locked library sheet; dry-run writes only under the run folder."""
    if mode == "dry-run":
        path = _run_fact_sheet_path(run_dir, sheet.brand_id)
        _write_yaml(path, sheet.model_dump(mode="json"))
        return path
    path = _library_fact_sheet_path(library, sheet.brand_id)
    _write_yaml(path, sheet.model_dump(mode="json"))
    library.fact_sheets[sheet.brand_id] = sheet
    return path


def _is_filled(value: Any) -> bool:
    return value not in (None, "", [])


def _missing_slots(sheet: FactSheet | None, needed: list[str]) -> list[str]:
    if sheet is None:
        return list(needed)
    return [s for s in needed if not _is_filled(sheet.slots.get(s))]


def _askable_slots(slot_names: list[str]) -> list[str]:
    return [s for s in slot_names if s not in DERIVED_SLOTS]


def _brand_context_replies(messages: list[dict[str, Any]]) -> str:
    """Only the brand's own context-stage replies — never FyBud / system text."""
    lines = []
    for m in messages:
        if m.get("stage") != "context":
            continue
        if m.get("role") in ("interviewer", "system", "extractor"):
            continue
        if m.get("speaker") in ("FyBud", "lab"):
            continue
        text = (m.get("text") or "").strip()
        if text:
            lines.append(text)
    return "\n".join(lines)


def _slot_hint_value(brand: BrandEntry, slot_name: str) -> Any:
    slot = getattr(brand.slots, slot_name)
    if isinstance(slot, NumericSlot):
        hint = slot.hint if slot.hint is not None else slot.min
        # Keep counts/days as ints when the range is integral.
        if float(hint).is_integer() and float(slot.min).is_integer() and float(slot.max).is_integer():
            return int(hint)
        return float(hint)
    if isinstance(slot, CandidateSlot):
        # No min/max ⇒ single pick (e.g. primary_pain).
        if slot.min is None and slot.max is None:
            return slot.candidates[0]
        n = slot.min or 1
        n = max(1, min(n, len(slot.candidates)))
        return list(slot.candidates[:n])
    raise SessionError(f"Brand {brand.id} has no slot named {slot_name!r}")


def _open_questions_block(
    slot_names: list[str],
    *,
    single_number_slots: set[str] | frozenset[str] | None = None,
) -> str:
    prefer_single = single_number_slots or set()
    lines = []
    for name in _askable_slots(slot_names):
        if name in prefer_single:
            label = name.replace("_", " ")
            q = (
                f"You mentioned a range for {label} — "
                "what's a typical single number for your brand (not a min/max)?"
            )
        else:
            q = SLOT_OPEN_QUESTIONS.get(
                name, f"Tell me about your {name.replace('_', ' ')} in plain language."
            )
        lines.append(f"- ({name}) {q}")
    return "\n".join(lines)


def _sentence_containing(text: str, needles: tuple[str, ...]) -> str | None:
    """Return the full sentence that contains any needle (never a fixed-width cut)."""
    if not text or not text.strip():
        return None
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    # Also split on newlines as soft sentence boundaries.
    sentences: list[str] = []
    for part in parts:
        sentences.extend(s.strip() for s in part.split("\n") if s.strip())
    lowered_needles = [n.lower() for n in needles if n and str(n).strip()]
    for sent in sentences:
        low = sent.lower()
        if any(n in low for n in lowered_needles):
            return sent.strip()
    return None


def _snippet_around(text: str, keywords: tuple[str, ...], limit: int = 120) -> str:
    """Deprecated cut helper — prefer `_sentence_containing` for evidence."""
    sent = _sentence_containing(text, keywords)
    if sent:
        return sent
    return text.strip().replace("\n", " ")[:limit]


def _infer_level(text: str) -> str | None:
    low = text.lower()
    high_hits = (
        "very volatile",
        "highly volatile",
        "extremely",
        "wildly",
        "huge swings",
        "high volatility",
        "chaotic demand",
    )
    low_hits = (
        "very stable",
        "quite stable",
        "steady",
        "calm",
        "predictable",
        "low volatility",
        "not swingy",
        "flat demand",
    )
    mid_hits = (
        "swingy",
        "volatile",
        "moderate",
        "campaign",
        "promotional",
        "spiky",
        "uneven",
        "up and down",
    )
    if any(h in low for h in high_hits):
        return "high"
    if any(h in low for h in low_hits):
        return "low"
    if any(h in low for h in mid_hits):
        return "medium"
    return None


def _level_to_numeric(level: str, lo: float, hi: float) -> float:
    t = {"low": 0.2, "medium": 0.5, "high": 0.8}[level]
    return round(lo + t * (hi - lo), 2)


def _derive_demand_volatility(
    brand: BrandEntry, brand_text: str
) -> tuple[float | None, str | None]:
    level = _infer_level(brand_text)
    if level is None:
        return None, None
    slot = brand.slots.demand_volatility
    value = _level_to_numeric(level, float(slot.min), float(slot.max))
    # Clamp into range.
    value = min(float(slot.max), max(float(slot.min), value))
    quote = _sentence_containing(
        brand_text,
        ("swing", "volatil", "demand", "campaign", "stable", "steady", "calm"),
    ) or brand_text.strip()
    return value, f"derived from: {quote}"


def _derive_replenishment_cycle_days(
    brand: BrandEntry, brand_text: str
) -> tuple[int | None, str | None]:
    low = brand_text.lower()
    slot = brand.slots.replenishment_cycle_days
    lo, hi = int(slot.min), int(slot.max)
    days: int | None = None
    quote = None

    m = re.search(
        r"every\s+(\d+)\s*day",
        low,
    )
    if m:
        days = int(m.group(1))
        quote = _sentence_containing(brand_text, ("every",))
    elif "biweekly" in low or "every two weeks" in low or "fortnight" in low:
        days = 14
        quote = _sentence_containing(brand_text, ("biweekly", "two weeks", "fortnight"))
    elif "weekly" in low or "every week" in low:
        days = 7
        quote = _sentence_containing(brand_text, ("week",))
    elif "monthly" in low or "every month" in low:
        days = 30
        quote = _sentence_containing(brand_text, ("month",))
    elif "daily" in low or "every day" in low:
        days = 1
        quote = _sentence_containing(brand_text, ("daily", "every day"))
    elif any(w in low for w in ("reorder often", "replenish often", "frequent reorder")):
        days = lo
        quote = _sentence_containing(brand_text, ("often", "frequent"))
    elif any(w in low for w in ("slow replenish", "infrequent", "rarely reorder")):
        days = hi
        quote = _sentence_containing(brand_text, ("slow", "infrequent", "rarely"))
    elif any(w in low for w in ("reorder", "replenish", "restock", "cycle")):
        # Mentioned but no clear cadence → mid of range
        days = int(round((lo + hi) / 2))
        quote = _sentence_containing(brand_text, ("reorder", "replenish", "restock", "cycle"))

    if days is None:
        return None, None
    days = min(hi, max(lo, days))
    return days, f"derived from: {quote or brand_text.strip()}"


def _derive_slots(
    brand: BrandEntry, brand_text: str, needed: list[str]
) -> tuple[dict[str, Any], dict[str, str]]:
    """Infer derived slots from brand prose; never invent without a textual cue."""
    values: dict[str, Any] = {}
    evidence: dict[str, str] = {}
    if "demand_volatility" in needed:
        val, ev = _derive_demand_volatility(brand, brand_text)
        values["demand_volatility"] = val
        if ev:
            evidence["demand_volatility"] = ev
    if "replenishment_cycle_days" in needed:
        val, ev = _derive_replenishment_cycle_days(brand, brand_text)
        values["replenishment_cycle_days"] = val
        if ev:
            evidence["replenishment_cycle_days"] = ev
    return values, evidence


def _private_realism_block(brand: BrandEntry, slot_names: list[str]) -> str:
    """Brand-only guardrails — never leak numeric min/max (those are for validation only)."""
    lines = [
        "PRIVATE REALISM GUARDRAILS (do not quote these; stay realistic):",
    ]
    for name in _askable_slots(slot_names):
        slot = getattr(brand.slots, name)
        label = name.replace("_", " ")
        if isinstance(slot, NumericSlot):
            # Do NOT include slot.min/slot.max — brands echo them back as fake answers.
            lines.append(
                f"- stay realistic: {label} — give one typical number for your brand, "
                "not a min/max range"
            )
        elif isinstance(slot, CandidateSlot):
            lo = slot.min if slot.min is not None else 1
            hi = slot.max if slot.max is not None else lo
            lines.append(
                f"- stay realistic: {label} about {lo}-{hi} "
                "option(s) that fit your country and industry"
            )
    lines.append(
        "Answer naturally in prose (2–5 sentences). "
        "Do not recite field names, ranges, or sound like a form."
    )
    return "\n".join(lines)


def _chunk_slots(slot_names: list[str], max_turns: int = MAX_CONTEXT_FYBUD_TURNS) -> list[list[str]]:
    if not slot_names:
        return []
    turns = min(max_turns, len(slot_names))
    chunks: list[list[str]] = [[] for _ in range(turns)]
    for i, name in enumerate(slot_names):
        chunks[i % turns].append(name)
    return [c for c in chunks if c]


# Synonyms → canonical labels (applied before candidate matching).
_VALUE_SYNONYMS: dict[str, str] = {
    "website": "Website",
    "our website": "Website",
    "own website": "Website",
    "own site": "Website",
    "our site": "Website",
    "web site": "Website",
    "d2c": "Website",
    "d2c site": "Website",
    "d2c store": "Website",
    "shopify store": "Website",
    "our shopify store": "Website",
    "shopify site": "Website",
}


def _normalize_synonym(value: str) -> str:
    raw = value.strip()
    if not raw:
        return raw
    key = re.sub(r"\s+", " ", raw.lower())
    if key in _VALUE_SYNONYMS:
        return _VALUE_SYNONYMS[key]
    # Soft prefix/suffix forms: "our website shop", "website only"
    for syn, canon in _VALUE_SYNONYMS.items():
        if syn in key and len(syn) >= 4:
            return canon
    return raw


# Phrase forms first so "a couple" / "a single" win over bare "a" / "couple".
_NUMBER_WORD_PHRASES: tuple[tuple[str, float], ...] = (
    ("a couple of", 2),
    ("a couple", 2),
    ("a single", 1),
    ("one single", 1),
    ("half a dozen", 6),
)
_NUMBER_WORDS: dict[str, float] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fifteen": 15,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "hundred": 100,
    "single": 1,
    "couple": 2,
    "dozen": 12,
}


def normalize_number_words(text: str) -> str:
    """Replace number words with digits so evidence can match extracted numbers.

    Examples: "one central warehouse" → "1 central warehouse",
    "a couple" → "2", "six days" → "6 days".
    """
    if not text:
        return text
    out = text
    for phrase, num in _NUMBER_WORD_PHRASES:
        out = re.sub(
            rf"\b{re.escape(phrase)}\b",
            f"{num:g}",
            out,
            flags=re.IGNORECASE,
        )
    # "a/an <noun>" often means one when next to warehouse/node/day counts.
    out = re.sub(
        r"\b(?:a|an)\s+(?=central\b|warehouse\b|node\b|facility\b|location\b|day\b|week\b)",
        "1 ",
        out,
        flags=re.IGNORECASE,
    )
    for word, num in _NUMBER_WORDS.items():
        out = re.sub(
            rf"\b{re.escape(word)}\b",
            f"{num:g}",
            out,
            flags=re.IGNORECASE,
        )
    return out


def _match_candidate(value: str, candidates: list[str]) -> str | None:
    raw = _normalize_synonym(value).strip()
    if not raw:
        return None
    low = raw.lower()
    for c in candidates:
        if c.lower() == low:
            return c
    for c in candidates:
        if c.lower() in low or low in c.lower():
            return c
    # Synonym canonical may itself be a candidate (e.g. Website).
    for c in candidates:
        if c.lower() == _normalize_synonym(raw).lower():
            return c
    return None


def _pick_raw_value(brand: BrandEntry, item: SlotValue) -> Any:
    """Choose value_text / value_list / value_number from the fixed-shape item."""
    try:
        slot_def = getattr(brand.slots, item.slot)
    except AttributeError:
        slot_def = None
    if isinstance(slot_def, NumericSlot):
        return item.value_number
    if isinstance(slot_def, CandidateSlot):
        # Single-pick slots (no min/max) use text; multi-pick use the list.
        if slot_def.min is None and slot_def.max is None:
            return item.value_text
        if item.value_list is not None:
            return item.value_list
        return item.value_text
    if item.value_list is not None:
        return item.value_list
    if item.value_number is not None:
        return item.value_number
    return item.value_text


def _split_list_items(value: Any) -> list[str] | None:
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    if isinstance(value, str):
        parts = [p.strip() for p in re.split(r",|\band\b", value) if p.strip()]
        return parts
    return None


def _validate_slot_value(
    brand: BrandEntry, name: str, value: Any
) -> tuple[Any | None, str | None, list[str]]:
    """Return (normalized_value, error, new_values).

    ``new_values`` are brand-stated items kept outside the candidate list (≤2).
    Drop the slot only when nothing usable remains.
    """
    if value is None:
        return None, "not mentioned", []
    slot = getattr(brand.slots, name)
    if isinstance(slot, NumericSlot):
        # String ranges are handled by `_validate_extraction` (follow-up / midpoint).
        if isinstance(value, str) and _parse_number_range(value) is not None:
            return None, "answered with a range", []
        raw_num = value
        if isinstance(value, str):
            normalized = normalize_number_words(value).strip()
            try:
                raw_num = float(normalized)
            except (TypeError, ValueError):
                m = re.search(r"-?\d+(?:\.\d+)?", normalized)
                if m:
                    raw_num = float(m.group(0))
        try:
            num = float(raw_num)
        except (TypeError, ValueError):
            return None, f"not a number ({value!r})", []
        # Reject only non-positive or absurdly above the roster max.
        hard_max = float(slot.max) * 10.0
        if num <= 0 or num > hard_max:
            return None, f"{num} outside hard bounds (0, {hard_max:g}]", []
        outside = num < float(slot.min) or num > float(slot.max)
        note = "outside roster range" if outside else None
        if float(slot.min).is_integer() and float(slot.max).is_integer() and float(num).is_integer():
            return int(num), note, []
        return float(num), note, []
    if isinstance(slot, CandidateSlot):
        if slot.min is None and slot.max is None:
            if not isinstance(value, str):
                value = str(value)
            matched = _match_candidate(value, slot.candidates)
            if matched is None:
                text = _normalize_synonym(value).strip()
                if len(text) < 4:
                    return None, "too vague or empty", []
                return text, None, []
            return matched, None, []
        items = _split_list_items(value)
        if items is None:
            return None, f"expected a list of options, got {type(value).__name__}", []
        normalized: list[str] = []
        new_values: list[str] = []
        for item in items:
            matched = _match_candidate(item, slot.candidates)
            if matched is not None:
                if matched not in normalized:
                    normalized.append(matched)
                continue
            # Accept up to 2 clearly-stated values outside the candidate list.
            canon = _normalize_synonym(item).strip()
            if len(canon) < 2:
                continue
            # Prefer canonical label if it matches a candidate after synonym map.
            rematch = _match_candidate(canon, slot.candidates)
            if rematch is not None:
                if rematch not in normalized:
                    normalized.append(rematch)
                continue
            if len(new_values) >= 2:
                continue
            if canon not in normalized and canon not in new_values:
                new_values.append(canon)
                normalized.append(canon)
        if not normalized:
            return None, "nothing usable matched the brand's words", []
        return normalized, None, new_values
    return None, f"unknown slot type for {name}", []


_NUMBER_RANGE_RE = re.compile(
    r"(?P<a>\d+(?:\.\d+)?)\s*(?:-|–|—|to)\s*(?P<b>\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_BETWEEN_RANGE_RE = re.compile(
    r"between\s+(?P<a>\d+(?:\.\d+)?)\s+and\s+(?P<b>\d+(?:\.\d+)?)",
    re.IGNORECASE,
)


def _parse_number_range(text: Any) -> tuple[float, float] | None:
    """Return (lo, hi) if ``text`` clearly states a numeric range."""
    if text is None or isinstance(text, (int, float)):
        return None
    s = str(text).strip()
    if not s:
        return None
    m = _BETWEEN_RANGE_RE.search(s) or _NUMBER_RANGE_RE.search(s)
    if not m:
        return None
    a, b = float(m.group("a")), float(m.group("b"))
    if a == b:
        return None
    return (min(a, b), max(a, b))


def _number_appears_in_text(text: str, num: float) -> bool:
    if not text:
        return False
    # Normalise number words before looking for digits ("one warehouse" → "1 warehouse").
    body = normalize_number_words(text)
    compact = body.replace(",", "")
    if abs(num - round(num)) < 1e-9:
        n = int(round(num))
        return re.search(rf"(?<![\d.]){n}(?![\d.])", compact) is not None
    token = f"{num:g}"
    return token in compact


def _strip_evidence_annotation(evidence: str) -> str:
    return re.sub(r"\s*\[new:.*?\]\s*$", "", (evidence or "").strip()).strip()


def _evidence_supports_value(
    brand: BrandEntry,
    name: str,
    value: Any,
    evidence: str,
    *,
    range_source: tuple[float, float] | None = None,
) -> bool:
    """Evidence must mention the saved value (or the range it came from)."""
    body = _strip_evidence_annotation(evidence)
    if not body or body == "(no quote captured)":
        return False
    try:
        slot = getattr(brand.slots, name)
    except AttributeError:
        return True
    if isinstance(slot, NumericSlot):
        try:
            num = float(value)
        except (TypeError, ValueError):
            return False
        if _number_appears_in_text(body, num):
            return True
        if range_source is not None:
            lo, hi = range_source
            return _number_appears_in_text(body, lo) and _number_appears_in_text(body, hi)
        return False
    if isinstance(value, list):
        low = body.lower()
        return any(str(v).lower() in low for v in value if str(v).strip())
    if isinstance(value, str) and value.strip():
        low = body.lower()
        tokens = re.findall(r"[a-z0-9]{4,}", value.lower())
        if tokens:
            return any(t in low for t in tokens)
        return value.lower() in low
    return True


def _midpoint_for_slot(
    brand: BrandEntry, name: str, lo: float, hi: float
) -> Any | None:
    """Clamp midpoint into the roster numeric bounds — never prefer the minimum."""
    slot = getattr(brand.slots, name)
    if not isinstance(slot, NumericSlot):
        return None
    mid = (lo + hi) / 2.0
    if float(slot.min).is_integer() and float(slot.max).is_integer():
        mid = float(round(mid))
    mid = max(float(slot.min), min(float(slot.max), mid))
    if float(slot.min).is_integer() and float(slot.max).is_integer() and float(mid).is_integer():
        return int(mid)
    return float(mid)


def _find_stated_number_range(
    *,
    raw: Any,
    quote: str,
    brand_replies: str,
) -> tuple[float, float] | None:
    """Detect a brand-stated numeric range (raw string, quote, or reply sentence).

    Scoped to the quote / value sentence — never scan the whole transcript for
    an unrelated range (e.g. warehouses while filling lead_time_days).
    """
    for blob in (raw, quote):
        rng = _parse_number_range(blob)
        if rng is not None:
            return rng
    needles: list[str] = []
    if quote:
        needles.extend(w for w in re.findall(r"[A-Za-z0-9]+", quote) if len(w) > 2)
    if isinstance(raw, (int, float)) or (isinstance(raw, str) and raw.strip()):
        needles.append(str(raw))
    if not needles:
        return None
    sentence = _sentence_containing(brand_replies, tuple(needles))
    if not sentence:
        return None
    return _parse_number_range(sentence)


def _evidence_sentence(
    brand_replies: str,
    *,
    needles: tuple[str, ...],
    extractor_quote: str | None,
    new_values: list[str] | None = None,
    require_all: tuple[str, ...] | None = None,
) -> str:
    """Full sentence the value came from; annotate out-of-list values as new."""
    sentence = None
    if require_all:
        # Prefer a sentence that contains every required token (e.g. both range ends).
        parts = re.split(r"(?<=[.!?])\s+", (brand_replies or "").strip())
        sentences: list[str] = []
        for part in parts:
            sentences.extend(s.strip() for s in part.split("\n") if s.strip())
        req = [r.lower() for r in require_all if r]
        for sent in sentences:
            low = sent.lower()
            if req and all(r in low for r in req):
                sentence = sent.strip()
                break
    if not sentence:
        sentence = _sentence_containing(brand_replies, needles)
    if not sentence and extractor_quote:
        sentence = _sentence_containing(extractor_quote, needles) or extractor_quote.strip()
    if not sentence:
        sentence = "(no quote captured)"
    if new_values:
        return f"{sentence} [new: {', '.join(new_values)}]"
    return sentence


def _validate_extraction(
    brand: BrandEntry,
    slot_names: list[str],
    extracted: SlotExtraction,
    brand_replies: str = "",
    *,
    accept_range_midpoint: bool = False,
) -> tuple[dict[str, Any], dict[str, str], list[str], list[str]]:
    """Validate extraction. Returns values, evidence, still_needed, range_pending.

    Range answers are deferred for a single-number follow-up unless
    ``accept_range_midpoint`` is set (then midpoint is saved, never the min).
    Evidence must support the value or the slot is treated as unstated.
    """
    by_slot = {item.slot: item for item in extracted.items}
    values: dict[str, Any] = {}
    evidence: dict[str, str] = {}
    still: list[str] = []
    range_pending: list[str] = []
    for name in slot_names:
        item = by_slot.get(name)
        if item is None:
            values[name] = None
            still.append(name)
            continue
        raw = _pick_raw_value(brand, item)
        quote = (item.evidence or "").strip()
        slot = getattr(brand.slots, name, None)
        range_source: tuple[float, float] | None = None
        normalized: Any | None = None
        new_vals: list[str] = []

        outside_roster = False
        if isinstance(slot, NumericSlot):
            range_source = _find_stated_number_range(
                raw=raw, quote=quote, brand_replies=brand_replies
            )
            single, err, new_vals = _validate_slot_value(brand, name, raw)
            outside_roster = err == "outside roster range"
            quote_is_range = _parse_number_range(quote) is not None or (
                isinstance(raw, str) and _parse_number_range(raw) is not None
            )
            if range_source is not None and (
                quote_is_range
                or single is None
                or abs(float(single) - range_source[0]) < 1e-9
                or abs(float(single) - range_source[1]) < 1e-9
            ):
                # Brand answered with a range (or extractor echoed an endpoint).
                if not accept_range_midpoint:
                    values[name] = None
                    still.append(name)
                    range_pending.append(name)
                    continue
                normalized = _midpoint_for_slot(brand, name, *range_source)
                if normalized is None:
                    values[name] = None
                    still.append(name)
                    continue
                outside_roster = False
            elif single is not None and (err is None or outside_roster):
                # Clear single number (follow-up may have superseded an earlier range).
                # Soft out-of-range answers are kept with a note on evidence.
                normalized = single
                range_source = None
            else:
                values[name] = None
                still.append(name)
                continue
        else:
            normalized, err, new_vals = _validate_slot_value(brand, name, raw)
            if err or normalized is None:
                values[name] = None
                still.append(name)
                continue

        needles: list[str] = []
        if range_source is not None:
            # Prefer the range endpoints / quote — avoid generic tokens like "to"
            # that match unrelated ranged sentences in the same reply.
            needles.extend([f"{range_source[0]:g}", f"{range_source[1]:g}"])
            if quote:
                needles.append(quote)
        elif isinstance(normalized, list):
            needles.extend(str(x) for x in normalized)
        else:
            needles.append(str(normalized))
        if isinstance(raw, list):
            needles.extend(str(x) for x in raw)
        elif isinstance(raw, str) and _parse_number_range(raw) is None:
            needles.append(raw)

        require_all = None
        if range_source is not None:
            require_all = (f"{range_source[0]:g}", f"{range_source[1]:g}")
        # Also search number-word forms so "one warehouse" finds the sentence for 1.
        word_needles: list[str] = []
        if not isinstance(normalized, list):
            try:
                target = float(normalized)
            except (TypeError, ValueError):
                target = None
            if target is not None:
                for word, num in _NUMBER_WORDS.items():
                    if abs(float(num) - target) < 1e-9:
                        word_needles.append(word)
                for phrase, num in _NUMBER_WORD_PHRASES:
                    if abs(float(num) - target) < 1e-9:
                        word_needles.append(phrase)
        ev = _evidence_sentence(
            brand_replies,
            needles=tuple([*needles, *word_needles]),
            extractor_quote=quote or None,
            new_values=new_vals or None,
            require_all=require_all,
        )
        if not _evidence_supports_value(
            brand, name, normalized, ev, range_source=range_source
        ):
            values[name] = None
            still.append(name)
            continue
        if outside_roster and "outside roster range" not in ev:
            ev = f"{ev} (outside roster range)"
        values[name] = normalized
        evidence[name] = ev
    return values, evidence, still, range_pending


# Back-compat alias used by older call sites / tests.
_apply_extraction = _validate_extraction


def _sheet_block(sheet: FactSheet) -> str:
    """Private model context only — never instruct the model to read this aloud."""
    payload = yaml.safe_dump(sheet.slots, sort_keys=False, allow_unicode=True).strip()
    return (
        "PRIVATE BRAND BACKGROUND (do not read aloud, do not list field-by-field, "
        "do not say 'fact sheet' or 'locked'):\n"
        + payload
    )


def _stated_facts_block(
    sheet: FactSheet | None,
    *,
    run_slot_answers: dict[str, Any] | None = None,
    earlier_brand_replies: list[str] | None = None,
) -> str:
    """Locked slots + this-run answers the brand must not contradict.

    Derived slots (demand_volatility, replenishment_cycle_days) stay out —
    the brand never stated them directly.
    """
    facts: dict[str, Any] = {}
    if sheet:
        for k, v in sheet.slots.items():
            if k in DERIVED_SLOTS:
                continue
            if _is_filled(v):
                facts[k] = v
    for k, v in (run_slot_answers or {}).items():
        if k in DERIVED_SLOTS:
            continue
        if _is_filled(v) and k not in facts:
            facts[k] = v
    lines: list[str] = []
    if facts or earlier_brand_replies:
        lines.append("Facts you have already stated — never contradict them:")
    if facts:
        for k, v in facts.items():
            lines.append(f"- {k}: {v}")
    if earlier_brand_replies:
        lines.append("Your earlier answers this run:")
        for reply in earlier_brand_replies:
            lines.append(f'"""{reply}"""')
    return "\n".join(lines)


def _merge_source_turn_ids(
    prior: dict[str, list[str]] | None,
    *,
    slot_names: list[str],
    turn_ids: list[str],
) -> dict[str, list[str]]:
    """Append this-run turn ids onto each named slot; never wipe prior ids."""
    out: dict[str, list[str]] = {
        k: list(v) for k, v in (prior or {}).items() if isinstance(v, list)
    }
    for name in slot_names:
        existing = out.setdefault(name, [])
        for tid in turn_ids:
            if tid and tid not in existing:
                existing.append(tid)
    return out


def _persona_block(brand: BrandEntry) -> str:
    p = brand.persona
    return (
        f"LOCAL CHARACTER / VIBE: {p.locale_vibe}\n"
        f"COMMUNICATION STYLE: {p.communication_style}\n"
        f"WHAT YOU EXPECT FROM VENDORS: {p.expectations}\n"
        f"FORMALITY: {p.formality}\n"
        f"LANGUAGE NOTES: {p.language_notes}\n"
        f"CONSTRAINT: {p.constraint}\n"
        f"NEGOTIATION CONCERN: {p.hidden_tradeoff}\n"
        f"MATURITY: {p.customer_maturity}\n"
        "Stay in character. Do not sound like a generic assistant."
    )


def _identity_line(brand: BrandEntry) -> str:
    i = brand.identity
    return (
        f"{i.name} ({i.id}) — fictional {i.industry} brand in {i.country} "
        f"({i.region}), {i.arr_band_label}."
    )


# Asks in the proposal are questions for the brand. The proposer must not answer
# them, and must not invent prices, terms, or features the proposal file omits.
PROPOSER_HONESTY_RULE = (
    "HONESTY: The proposal asks are questions for the brand. "
    "Never answer an ask yourself. Never state a price, a commercial term, "
    "or a feature that is not written in the proposal file. "
    "If the proposal lists no price, do not invent one. "
    "Do not promise anything in not_included or outside change_policy."
)

# $3,500/month, $1,500, ₹2.5 lakhs, USD 1,500, 3,000 rupees — not bare "30 days".
_CURRENCY_AMOUNT = re.compile(
    r"""
    (?:
        [$€£]\s?\d[\d,]*(?:\.\d+)?(?:\s?[kKmM])?
        (?:\s*/\s*(?:mo|month|yr|year|wk|week))?
      |
        ₹\s?\d[\d,]*(?:\.\d+)?
        (?:\s*(?:lakh|lakhs|crore|cr|k))?
        (?:\s*/\s*(?:mo|month|yr|year|wk|week))?
      |
        \b(?:USD|EUR|GBP|INR|Rs\.?)\s?\d[\d,]*(?:\.\d+)?(?:\s?[kKmM])?
        (?:\s*/\s*(?:mo|month|yr|year))?
      |
        \b\d[\d,]*(?:\.\d+)?\s?
        (?:USD|EUR|GBP|INR|dollars|rupees|lakh|lakhs|crore)
        (?:\s*/\s*(?:mo|month|yr|year))?
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)


def with_proposer_honesty(text: str) -> str:
    """Attach the honesty rule once to a proposer prompt or instruction."""
    body = (text or "").rstrip()
    if PROPOSER_HONESTY_RULE in body:
        return body
    if not body:
        return PROPOSER_HONESTY_RULE
    return body + "\n\n" + PROPOSER_HONESTY_RULE


def _compact_amount(text: str) -> str:
    return re.sub(r"[\s,]", "", text or "").lower()


def invented_currency_amounts(reply: str, proposal_text: str) -> list[str]:
    """Currency amounts in ``reply`` that do not appear in the proposal file.

    A match is allowed only when the same currency-marked amount is written in
    the proposal. Digits that show up as "30 days" do not count.
    """
    compact_prop = _compact_amount(proposal_text)
    found: list[str] = []
    seen: set[str] = set()
    for match in _CURRENCY_AMOUNT.finditer(reply or ""):
        raw = match.group(0).strip().rstrip(".,;")
        key = _compact_amount(raw)
        if not key or key in seen:
            continue
        seen.add(key)
        if key in compact_prop:
            continue
        stripped = raw.lstrip()
        symbol = ""
        if stripped and stripped[0] in "$₹€£":
            symbol = stripped[0]
        else:
            head = re.match(r"(usd|eur|gbp|inr|rs\.?)", stripped, re.I)
            if head:
                symbol = head.group(1).lower().replace(".", "")
        digits = re.search(r"\d[\d,]*(?:\.\d+)?", raw)
        if symbol and digits:
            core = f"{symbol}{_compact_amount(digits.group(0))}"
            if core.lower() in compact_prop:
                continue
        found.append(raw)
    return found


def proposal_source_text(proposal: ProposalSpec, library: Library | None = None) -> str:
    """Raw proposal file when the library has it; otherwise the loaded fields."""
    if library is not None:
        path = library.root / "proposals" / f"{proposal.id}.yaml"
        if path.is_file():
            return path.read_text(encoding="utf-8")
    parts = [
        proposal.title,
        proposal.summary,
        proposal.pitch,
        "\n".join(proposal.asks),
        "\n".join(q.prompt for q in proposal.close_questions),
        "\n".join(proposal.not_included),
        "\n".join(f"{c.name} {c.summary}" for c in proposal.capabilities),
        proposal.iteration_policy,
        ", ".join(proposal.change_policy.allowed),
    ]
    return "\n".join(parts)


def select_changes(
    brand_text: str,
    allowed: list[str],
    max_per_round: int,
) -> tuple[list[str], list[str]]:
    """Accept the first mentions that fit policy, never more than max_per_round."""
    low = (brand_text or "").lower()
    hits: list[tuple[int, str]] = []
    for item in allowed:
        positions: list[int] = []
        for token in (item.lower(), item.replace("_", " ").lower()):
            if not token:
                continue
            idx = low.find(token)
            if idx >= 0:
                positions.append(idx)
        if positions:
            hits.append((min(positions), item))
    hits.sort(key=lambda pair: (pair[0], pair[1]))
    cap = max(0, int(max_per_round))
    accepted = [item for _, item in hits[:cap]]
    chosen = set(accepted)
    declined = [item for _, item in hits if item not in chosen]
    return accepted, declined


def snapshot_tabs(snapshot: str) -> list[str]:
    match = re.search(r"(?m)^tabs:\s*(.+)$", snapshot or "")
    if not match:
        return []
    raw = match.group(1).strip()
    if not raw or raw.startswith("("):
        return []
    return [part.strip() for part in raw.split("|") if part.strip()]


def snapshot_figure(snapshot: str) -> str:
    """One of this brand's numbers from a text snapshot, with its label when present."""
    match = re.search(r"(?m)^metrics:\s*(.+)$", snapshot or "")
    if match:
        for part in match.group(1).split(";"):
            part = part.strip()
            if part and part.lower() != "none" and re.search(r"\d", part):
                return part
    for line in (snapshot or "").splitlines():
        if "|" not in line or not re.search(r"\d", line):
            continue
        for cell in line.split("|"):
            cell = cell.strip()
            if re.search(r"\d", cell):
                return cell
    return "the figures on this screen"


# A new field, metric, or workflow the proposal does not already present.
# "ROI in rupees" / "estimated impact" is a new capability even when the brand
# files it under card_clarity. Casual price talk ("ROI looks good") is not.
_NEW_CAPABILITY_RE = re.compile(
    r"(?i)("
    r"estimated\s+impact"
    r"|impact\s+field"
    r"|roi\s+in\s+(?:rupees|₹|inr)"
    r"|add(?:ing)?\s+(?:an?\s+)?(?:new\s+)?(?:[\w*]+\s+){0,6}(?:field|metric|kpi|column)\b"
    r"|new\s+(?:field|metric|kpi|feature|capability|column)\b"
    r"|real[- ]time\s+adjust"
    r"|write[- ]?backs?"
    r"|ticket\s+system"
    r"|owner\s+inbox"
    r"|integrat(?:e|ion)\s+with"
    r")"
)
_CLAUSE_PREFIX = re.compile(r"^(?:[-*•]+|\d+[.)])\s+")


def is_new_capability(text: str) -> bool:
    """True when the ask adds a capability rather than restyling the screen."""
    return bool(_NEW_CAPABILITY_RE.search(text or ""))


def extract_clauses(text: str) -> list[str]:
    """Bullets and numbered lines, or sentences when the ask is one paragraph."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return []
    if not any(_CLAUSE_PREFIX.match(ln) for ln in lines):
        parts = re.split(r"(?<=[.!?])\s+|\n+", (text or "").strip())
        return [part.strip() for part in parts if part.strip()]
    clauses: list[str] = []
    for line in lines:
        if _CLAUSE_PREFIX.match(line):
            clause = _CLAUSE_PREFIX.sub("", line).strip()
            if clause:
                clauses.append(clause)
        else:
            parts = re.split(r"(?<=[.!?])\s+", line)
            clauses.extend(part.strip() for part in parts if part.strip())
    return clauses


def partition_change_asks(text: str, allowed: list[str]) -> tuple[list[str], str]:
    """Split a brand reply into new-capability asks and the presentation remainder.

    ``allowed`` is the change_policy list. A clause that only restyles the
    screen stays in the presentation text so ``select_changes`` can map it.
    A new capability is removed even when the brand labelled it card_clarity.
    """
    del allowed  # presentation mapping stays in select_changes
    clauses = extract_clauses(text)
    features: list[str] = []
    kept: list[str] = []
    seen: set[str] = set()
    for clause in clauses:
        if is_new_capability(clause):
            key = re.sub(r"\s+", " ", clause.lower()).strip()
            if key and key not in seen:
                seen.add(key)
                features.append(clause.strip())
        else:
            kept.append(clause.strip())
    if not features:
        return [], text
    return features, "\n".join(kept).strip()


def feature_decline_sentence(ask: str) -> str:
    """One sentence. Live mode says this and does not apply the ask."""
    flat = re.sub(r"[*_`]", "", " ".join((ask or "").split())).strip().rstrip(".!?")
    if len(flat) > 140:
        flat = flat[:139].rstrip() + "…"
    if not flat:
        flat = "that request"
    return (
        f"We are declining this request ({flat}) because it is a new capability, "
        "not a presentation change."
    )


def description_failed_sentence(change: str) -> str:
    """One sentence used when a live description still fails after one retry."""
    label = (change or "that change").replace("_", " ").strip() or "that change"
    return (
        f"We are not applying {label} this round because a clear description "
        "could not be written."
    )


def description_sentence_usable(sentence: str, change: str, snapshot: str) -> bool:
    """False for an empty line, the dry-run template, or the live fallback."""
    sentence = (sentence or "").strip()
    if not sentence:
        return False
    low = sentence.lower()
    label = (change or "").replace("_", " ").lower()
    if low.startswith("accepted") or low in {(change or "").lower(), label}:
        return False
    if "applying your ask" in low:
        return False
    if sentence == concrete_change_sentence(change, snapshot):
        return False
    return True


def concrete_change_sentence(change: str, snapshot: str) -> str:
    """One sentence: which tab, what moves, which of the brand's numbers it shows."""
    tabs = snapshot_tabs(snapshot)
    first = tabs[0] if tabs else "opening screen"
    second = tabs[1] if len(tabs) > 1 else first
    figure = snapshot_figure(snapshot)
    recommendations = next((t for t in tabs if t.lower() == "recommendations"), first)
    if change == "tab_order":
        return (
            f"The {first} tab now opens first, ahead of {second}, "
            f"and that screen shows {figure}."
        )
    if change == "filters":
        return (
            f"On the {first} tab, the channel filter moves to the top "
            f"and the table keeps showing {figure}."
        )
    if change == "card_clarity":
        return (
            f"On the {recommendations} tab, each card states the cause next to {figure}."
        )
    if change == "export":
        return (
            f"On the {first} tab, the rows that show {figure} can be exported as CSV."
        )
    if change == "caveats":
        return (
            f"On the {first} tab, a caveat sits beside {figure} "
            f"so the read-only limit is visible."
        )
    label = change.replace("_", " ")
    return f"On the {first} tab, {label} now shows {figure}."


def coerce_change_descriptions(
    drafted: str,
    accepted: list[str],
    snapshot: str,
    *,
    brand_text: str = "",
    allow_template_fallback: bool = False,
) -> list[dict[str, str]]:
    """Parse drafted ``change_id: sentence`` lines from the proposer.

    Live mode keeps a usable model sentence and never substitutes the template.
    The fixed template is only used when ``allow_template_fallback`` is true
    (dry-run). A missing or template sentence is omitted so the caller can
    retry once and then decline that change.
    """
    by_change: dict[str, str] = {}
    allowed = set(accepted)
    for line in (drafted or "").splitlines():
        if ":" not in line:
            continue
        key, _, rest = line.partition(":")
        norm = key.strip().lstrip("-*").strip().lower().replace(" ", "_")
        sentence = rest.strip()
        if norm in allowed and sentence:
            by_change[norm] = sentence
    out: list[dict[str, str]] = []
    for item in accepted:
        sentence = by_change.get(item, "").strip()
        if not description_sentence_usable(sentence, item, snapshot):
            if not allow_template_fallback:
                continue
            sentence = concrete_change_sentence(item, snapshot)
        out.append({"change": item, "sentence": sentence, "ask": brand_text or ""})
    return out


def change_description_prompts(
    *,
    accepted: list[str],
    declined: list[str],
    snapshot: str,
    brand_text: str,
    max_per_round: int,
) -> tuple[str, str]:
    """Proposer prompt: one sentence per accepted change, from the brand's ask."""
    instructions = with_proposer_honesty(
        "You are FyBud describing changes you just accepted for this brand. "
        "For each accepted change write exactly one line in the form "
        "`change_id: one sentence`. Ground the sentence in the brand's own ask: "
        "echo what they asked for in their words, say what changes on which tab, "
        "and name which of this brand's real numbers from the snapshot it shows. "
        "Do not invent a generic template. Do not write a bare list such as "
        "'Accepted: filters, tab_order'. "
        f"Accept at most {max_per_round}, and only the ids you are given. "
        "Do not describe a declined change as done."
    )
    prompt = with_proposer_honesty(
        f"ACCEPTED (only these, max {max_per_round}): {', '.join(accepted) or '(none)'}\n"
        f"DECLINED: {', '.join(declined) or 'none'}\n"
        f"SNAPSHOT:\n{snapshot}\n"
        f"BRAND ASK (use their words):\n{brand_text}\n"
        "Write one concrete sentence per accepted change: their ask, which tab, "
        "what moves, and which of their snapshot numbers it shows."
    )
    return prompt, instructions


_REACTION_POSITIVE = ("clearer", "would help", "useful", "looks good", "this helps")
_REACTION_NEGATIVE = ("won't", "will not", "not useful", "worse", "no thanks", "refuse")


def score_change_reaction(text: str) -> int:
    """1–5 from the reaction wording. Separate from the round-1 pilot score."""
    low = (text or "").lower()
    positive = sum(1 for word in _REACTION_POSITIVE if word in low)
    negative = sum(1 for word in _REACTION_NEGATIVE if word in low)
    if negative > positive:
        return 2
    if positive > negative:
        return 4
    return 3


_COMMIT_YES = re.compile(
    r"\b(yes|we'll do it|happy to|can commit|agreed)\b"
    r"|\bwe will\b(?!\s+not\b)",
    re.I,
)
_COMMIT_NO = re.compile(
    r"\b(no|won't|will not|cannot|can't|refuse|not ready|we will not)\b",
    re.I,
)
_COMMIT_COND = re.compile(
    r"\b(maybe|if |conditional|depends|only if|provided|as long as)\b", re.I
)
_PILOT_SCORE_RE = re.compile(
    r"(?:pilot\s*(?:score|likelihood)?|score|rate(?:d)?|likelihood)\D{0,12}"
    r"([1-5])\s*(?:/|out of\s*)?5?"
    r"|([1-5])\s*/\s*5"
    r"|\b([1-5])\s*out of\s*5\b",
    re.I,
)
_PRICE_AMOUNT_RE = re.compile(
    r"(?:[$€£₹]|USD|EUR|GBP|INR|Rs\.?)\s?\d[\d,]*(?:\.\d+)?"
    r"(?:\s*(?:lakh|lakhs|crore|cr|k))?"
    r"(?:\s*/\s*(?:mo|month|yr|year))?"
    r"|\b\d[\d,]*(?:\.\d+)?\s?"
    r"(?:USD|EUR|GBP|INR|dollars|rupees|lakh|lakhs|crore)"
    r"(?:\s*/\s*(?:mo|month))?",
    re.I,
)


def _snippet_after(label: str, text: str, *, limit: int = 180) -> str:
    low = text.lower()
    idx = low.find(label.lower())
    if idx < 0:
        return ""
    chunk = text[idx + len(label) :].lstrip(" :-–—\n")
    for stop in ("\n", ". ", "? ", "! "):
        cut = chunk.find(stop)
        if 0 <= cut < limit:
            return chunk[:cut].strip(" :-–—")
    return chunk[:limit].strip(" :-–—")


def parse_close_answers(raw_text: str, *, questions: list[Any] | None = None) -> dict[str, Any]:
    """Heuristic parse of a brand's close reply into structured fields + raw_text."""
    text = (raw_text or "").strip()
    answers: dict[str, Any] = {"raw_text": text}
    score = None
    m = _PILOT_SCORE_RE.search(text)
    if m:
        for g in m.groups():
            if g:
                score = int(g)
                break
    if score is None:
        bare = re.search(r"\b([1-5])\b", text)
        if bare:
            score = int(bare.group(1))
    answers["pilot_score"] = score if score is not None else None

    commit = None
    commit_chunk = _snippet_after("commit", text) or _snippet_after("time and data", text) or text
    yes_m = _COMMIT_YES.search(commit_chunk)
    no_m = _COMMIT_NO.search(commit_chunk)
    # "Yes … we refuse customer PII" must stay yes — prefer the earlier cue.
    if yes_m and no_m:
        commit = "yes" if yes_m.start() <= no_m.start() else "no"
    elif yes_m:
        commit = "yes"
    elif no_m:
        commit = "no"
    elif _COMMIT_COND.search(commit_chunk) or _COMMIT_COND.search(text):
        commit = "conditional"
    answers["commit_time_and_data"] = commit

    price_chunk = (
        _snippet_after("price", text)
        or _snippet_after("pay", text)
        or _snippet_after("month", text)
        or ""
    )
    amount_match = _PRICE_AMOUNT_RE.search(price_chunk) or _PRICE_AMOUNT_RE.search(text)
    amount = amount_match.group(0).strip() if amount_match else None
    price_text = price_chunk or (f"mentioned {amount}" if amount else "")
    answers["price_reaction"] = price_text or None
    if amount:
        answers["price_amount"] = amount

    data_chunk = (
        _snippet_after("refuse", text)
        or _snippet_after("won't share", text)
        or _snippet_after("will not share", text)
        or _snippet_after("data", text)
    )
    answers["data_wont_share"] = data_chunk or None

    obj_chunk = (
        _snippet_after("objection", text)
        or _snippet_after("biggest concern", text)
        or _snippet_after("worry", text)
    )
    answers["top_objection"] = obj_chunk or None

    # Keep ids that the proposal listed even if empty.
    for q in questions or []:
        qid = getattr(q, "id", None) or (q.get("id") if isinstance(q, dict) else None)
        if qid and qid not in answers:
            answers[qid] = None
    return answers


def dry_run_close_answers(raw_text: str) -> dict[str, Any]:
    return {
        "raw_text": raw_text,
        "pilot_score": 3,
        "commit_time_and_data": "conditional",
        "price_reaction": "low four figures local currency",
        "data_wont_share": "customer PII",
        "top_objection": "disruption risk and unclear owner bandwidth",
    }


def _proposal_pitch_block(proposal: ProposalSpec) -> str:
    caps = ", ".join(f"{c.name}" for c in proposal.capabilities)
    not_in = ", ".join(proposal.not_included) or "(none listed)"
    asks = "\n".join(f"- {a}" for a in proposal.asks) or "- (no asks listed)"
    return (
        f"PROPOSAL: {proposal.title}\n"
        f"PITCH:\n{proposal.pitch.strip()}\n\n"
        f"CAPABILITIES: {caps}\n"
        f"NOT INCLUDED (do not promise): {not_in}\n"
        f"ASKS:\n{asks}\n"
        f"CHANGE POLICY: may adjust {', '.join(proposal.change_policy.allowed)}; "
        f"max {proposal.change_policy.max_per_round} per round."
    )


def _detect_drift(sheet: FactSheet, brand_text: str) -> list[str]:
    """Heuristic: flag locked list-values that the brand now contradicts."""
    notes: list[str] = []
    low = brand_text.lower()
    for key, value in sheet.slots.items():
        if not isinstance(value, list):
            continue
        for item in value:
            token = str(item).strip()
            if len(token) < 4:
                continue
            # Drift if brand explicitly denies a locked channel/pain item
            denials = (
                f"not {token.lower()}",
                f"don't use {token.lower()}",
                f"do not use {token.lower()}",
                f"no longer on {token.lower()}",
            )
            if any(d in low for d in denials):
                notes.append(f"{key}: brand denied locked value {token!r}")
    return notes


def _extract_slots_dry(
    brand: BrandEntry,
    missing: list[str],
    source_turn_ids: dict[str, list[str]] | list[str],
) -> FactSheet:
    """Dry-run only: fill from roster hints."""
    slots = {name: _slot_hint_value(brand, name) for name in missing}
    evidence = {name: "(dry-run hint)" for name in missing}
    locked_slots = sorted(k for k, v in slots.items() if _is_filled(v))
    if isinstance(source_turn_ids, list):
        per_slot = {name: list(source_turn_ids) for name in locked_slots}
    else:
        per_slot = {k: list(v) for k, v in source_turn_ids.items()}
    return FactSheet(
        brand_id=brand.id,
        slots=slots,
        evidence=evidence,
        locked_slots=locked_slots,
        source_turn_ids=per_slot,
        filled_at=datetime.now(timezone.utc).isoformat(),
        locked=True,
    )


def _role_for_turn(roles: list[str], turn: int) -> str:
    if not roles:
        return "Operations Lead"
    return roles[(turn - 1) % len(roles)]


# --- per-brand session ------------------------------------------------------


class BrandSession:
    def __init__(
        self,
        *,
        run_id: str,
        run_dir: Path,
        brand: BrandEntry,
        problem: ProblemSpec,
        proposal: ProposalSpec,
        library: Library,
        experiment: ExperimentConfig,
        meter: BudgetMeter,
        events: EventLog,
        client: Any | None,
    ):
        self.run_id = run_id
        self.run_dir = run_dir
        self.brand = brand
        self.problem = problem
        self.proposal = proposal
        self.library = library
        self.experiment = experiment
        self.meter = meter
        self.events = events
        self.client = client
        self.mode = experiment.run.mode
        try:
            self.pack: ProblemPack | None = get_pack(problem.pack)
        except KeyError as e:
            raise SessionError(str(e)) from e
        stages = experiment.active_stages()
        # Talk-only problems never run a demo stage (no pack data / demo app).
        if self.pack is None:
            stages = [s for s in stages if s != "demo"]
        self.stages = stages
        self.messages: list[dict[str, Any]] = []
        # Read library fact sheet when present (dry-run: read-only). Canned fill
        # is used only when no library sheet exists; dry-run never writes the library.
        self.sheet = _load_fact_sheet(
            _library_fact_sheet_path(library, brand.id), brand.id
        )
        self.turn = 0
        self.close_payload: dict[str, Any] | None = None
        self.change_requests: list[dict[str, Any]] = []
        self._dry_counters: dict[str, int] = {}
        # This-run answers the brand must not contradict (slot values + raw replies).
        self.run_slot_answers: dict[str, Any] = {}
        self._context_brand_replies: list[str] = []
        self.data_dir: Path | None = None
        self.data_fingerprint: str = ""
        self._change_round_scores: list[int] = []

    def _next_turn(self) -> int:
        self.turn += 1
        return self.turn

    def _record(
        self,
        *,
        stage: str,
        speaker: str,
        role: str,
        text: str,
        model: str = "dry-run",
        tokens: int = 0,
        cost_usd: float = 0.0,
        snapshot_tokens: int | None = None,
    ) -> dict[str, Any]:
        turn = self._next_turn()
        event = {
            "run_id": self.run_id,
            "brand_id": self.brand.id,
            "stage": stage,
            "turn": turn,
            "speaker": speaker,
            "role": role,
            "text": text,
            "model": model,
            "tokens": tokens,
            "cost_usd": round(cost_usd, 6),
        }
        if snapshot_tokens is not None:
            event["snapshot_tokens"] = int(snapshot_tokens)
        self.events.emit(event)
        self.messages.append(event)
        return event

    def _history(self, take: int = 16) -> str:
        return "\n".join(
            f"{m['speaker']} ({m['role']}): {m['text']}" for m in self.messages[-take:]
        )

    def _dry_index(self, key: str) -> int:
        n = self._dry_counters.get(key, 0)
        self._dry_counters[key] = n + 1
        return n

    def _brand_reply(
        self,
        *,
        stage: str,
        role: str,
        prompt: str,
        private_slots: list[str] | None = None,
    ) -> tuple[str, str, int, float]:
        stated = _stated_facts_block(
            self.sheet,
            run_slot_answers=self.run_slot_answers,
            earlier_brand_replies=list(self._context_brand_replies),
        )
        if self.mode == "dry-run":
            text = self._canned_brand(stage=stage, role=role)
            return text, "dry-run", 0, 0.0
        assert self.client is not None
        instructions = (
            f"You are the {role} of {self.brand.identity.name}.\n"
            f"{_identity_line(self.brand)}\n"
            f"{_persona_block(self.brand)}\n"
            "Answer in 2–5 concrete sentences of natural prose. This is a fictional brand."
        )
        if stated:
            instructions += "\n\n" + stated
        if private_slots:
            instructions += "\n\n" + _private_realism_block(self.brand, private_slots)
        text, tin, tout, cost = live_call(
            self.client,
            model=self.experiment.run.brand_model,
            instructions=instructions,
            input_text=prompt,
            max_output=700,
            meter=self.meter,
        )
        return text, self.experiment.run.brand_model, tin + tout, cost

    def _note_brand_context_reply(self, text: str) -> None:
        cleaned = (text or "").strip()
        if cleaned:
            self._context_brand_replies.append(cleaned)

    def _remember_run_slots(self, values: dict[str, Any]) -> None:
        for k, v in values.items():
            if _is_filled(v) and k not in self.run_slot_answers:
                self.run_slot_answers[k] = v

    def _pack_data_dir(self) -> Path:
        """Live → library brands/data; dry-run → run folder (don't overwrite library packs)."""
        if self.mode == "dry-run":
            return self.run_dir / "data" / self.brand.id / self.problem.id
        return (
            self.library.root
            / "brands"
            / "data"
            / self.brand.id
            / self.problem.id
        )

    def _fingerprint_block(self) -> str:
        if not self.data_fingerprint:
            return ""
        return (
            "\nBrand KPI fingerprint (from pack data — use as grounding, "
            f"do not invent numbers):\n{self.data_fingerprint}\n"
        )

    def _ensure_pack_data(self) -> None:
        """After context: generate pack data from the locked fact sheet (if any)."""
        if self.pack is None:
            return
        if self.sheet is None:
            self._record(
                stage="context",
                speaker="lab",
                role="system",
                text="Pack data skipped — no fact sheet available.",
                model="system",
            )
            return
        if not _is_filled(self.sheet.slots.get("channels")):
            self._record(
                stage="context",
                speaker="lab",
                role="system",
                text="Pack data skipped — channels not locked on the fact sheet yet.",
                model="system",
            )
            return
        out_dir = self._pack_data_dir()
        try:
            self.data_dir = self.pack.generate_data(
                self.brand, self.sheet, self.problem, out_dir
            )
            self.data_fingerprint = self.pack.fingerprint(self.data_dir)
            note = f"Pack data ready at {self.data_dir}."
            if self.data_fingerprint:
                note += f" KPI fingerprint: {self.data_fingerprint}"
            self._record(
                stage="context",
                speaker="lab",
                role="system",
                text=note,
                model="system",
            )
        except Exception as e:  # noqa: BLE001 — never fail the brand on pack data
            self._record(
                stage="context",
                speaker="lab",
                role="system",
                text=f"Pack data failed: {e}",
                model="system",
            )

    def _extract_slots_live(
        self, *, slot_names: list[str], brand_replies: str
    ) -> tuple[SlotExtraction | None, str, int, float, str | None]:
        """Structured extract with minimal reasoning + one retry on truncated output.

        Returns (parsed_or_None, model, tokens, cost, error_or_None). On persistent
        failure parsed is None and error explains why — caller must continue.
        """
        assert self.client is not None
        askable = _askable_slots(slot_names)
        if not askable:
            return SlotExtraction(items=[]), "none", 0, 0.0, None

        instructions = (
            "Extract operating-slot values ONLY from the brand's own replies below. "
            "Return exactly one item per requested slot. "
            "Use value_list for multi-select slots (e.g. channels, sku_mix), "
            "value_number for numeric slots, and value_text for single text slots "
            "(e.g. primary_pain). Set every unused value_* field to null. "
            "If a slot was not clearly stated, set all value_* fields to null. "
            "If the brand only gave a min–max range for a numeric slot "
            "(e.g. '2 to 8 days'), set value_number to null and put that "
            "range phrase in evidence — do not pick the minimum. "
            "Do not invent values, do not use interviewer suggestions, "
            "and do not fill from prior knowledge. "
            "Set evidence to a short verbatim brand quote that contains the "
            "value (or the range it came from), or null if unset."
        )
        prompt = (
            f"SLOTS TO EXTRACT (one item each, exact names): {', '.join(askable)}\n\n"
            f"BRAND REPLIES ONLY:\n{brand_replies}\n"
        )
        model = self.experiment.run.interviewer_model
        budget = EXTRACT_MAX_OUTPUT
        total_tokens = 0
        total_cost = 0.0
        last_err: str | None = None

        for attempt in range(2):
            try:
                parsed, tin, tout, cost = live_parse(
                    self.client,
                    model=model,
                    instructions=instructions,
                    input_text=prompt,
                    text_format=SlotExtraction,
                    max_output=budget,
                    meter=self.meter,
                    reasoning_effort="minimal",
                )
                total_tokens += tin + tout
                total_cost += cost
                if not isinstance(parsed, SlotExtraction):
                    parsed = SlotExtraction.model_validate(parsed)
                return parsed, model, total_tokens, total_cost, None
            except Exception as e:  # noqa: BLE001 — never fail the brand on extract
                last_err = str(e)
                if attempt == 0:
                    budget = budget * 2
                    continue
                return None, model, total_tokens, total_cost, last_err
        return None, model, total_tokens, total_cost, last_err or "extraction_failed"

    def _fybud_reply(
        self,
        *,
        stage: str,
        prompt: str,
        instructions: str,
        proposer: bool = False,
    ) -> tuple[str, str, int, float]:
        if proposer:
            prompt = with_proposer_honesty(prompt)
            instructions = with_proposer_honesty(instructions)
        if self.mode == "dry-run":
            text = self._canned_fybud(stage=stage)
            model, tokens, cost = "dry-run", 0, 0.0
        else:
            assert self.client is not None
            text, tin, tout, cost = live_call(
                self.client,
                model=self.experiment.run.interviewer_model,
                instructions=instructions,
                input_text=prompt,
                max_output=700,
                meter=self.meter,
            )
            model, tokens = self.experiment.run.interviewer_model, tin + tout
        if proposer:
            self._flag_proposer_currency(stage, text)
        return text, model, tokens, cost

    def _proposal_file_text(self) -> str:
        return proposal_source_text(self.proposal, self.library)

    def _flag_proposer_currency(self, stage: str, text: str) -> list[str]:
        flags = invented_currency_amounts(text, self._proposal_file_text())
        if flags:
            self._record(
                stage=stage,
                speaker="lab",
                role="system",
                text=(
                    "HONESTY FLAG: proposer stated currency not in the proposal file: "
                    + ", ".join(flags)
                ),
                model="system",
            )
        return flags

    def _canned_brand(self, *, stage: str, role: str) -> str:
        i = self._dry_index(f"brand:{stage}")
        name = self.brand.identity.name
        country = self.brand.identity.country
        if stage == "context":
            missing = _missing_slots(self.sheet, self.problem.slots_needed)
            if missing:
                parts = []
                for slot in missing:
                    val = _slot_hint_value(self.brand, slot)
                    parts.append(f"{slot}={val}")
                return (
                    f"[{country} · {role}] For {name}, here is how we operate: "
                    + "; ".join(parts)
                    + "."
                )
            assert self.sheet is not None
            return (
                f"[{country} · {role}] Still operating as we told you earlier — "
                f"channels {self.sheet.slots.get('channels')}, "
                f"primary pain {self.sheet.slots.get('primary_pain')}."
            )
        if stage == "pitch":
            lines = [
                f"Interesting, but why would we need this versus our current workaround?",
                f"Our constraint is {self.brand.persona.constraint}. What proof before we adopt?",
                f"I worry about: {self.brand.persona.hidden_tradeoff}",
            ]
            return lines[i % len(lines)]
        if stage == "qa":
            lines = [
                "Which records do you need from us, and who owns the pilot?",
                "What is the smallest success criterion in 30 days?",
                "Can we limit this to one channel or warehouse first?",
                f"As {role}: how does this change our weekly ritual?",
            ]
            return lines[i % len(lines)]
        if stage == "demo":
            return (
                "The snapshot is readable. I'd want the top actions clearer and "
                "filters for our main channel before piloting."
            )
        if stage == "change_round":
            # Even calls are the ask (every allowed change, so the cap is visible).
            # Odd calls are the reaction to the described change.
            if i % 2 == 0:
                names = ", ".join(self.proposal.change_policy.allowed) or "the layout"
                return (
                    f"Please change all of these: {names}. "
                    "Put our highest-priority items on the first screen."
                )
            return (
                "The first screen is clearer and this would help. "
                "I still want one channel's numbers before a pilot."
            )
        if stage == "close":
            return (
                "Pilot score 3/5. Conditional on time-and-data if the pilot is one channel. "
                "Price: low four figures local currency. We won't share customer PII. "
                "Top objection: disruption risk and unclear owner bandwidth."
            )
        return f"[{name}] Acknowledged."

    def _canned_fybud(self, *, stage: str) -> str:
        i = self._dry_index(f"fybud:{stage}")
        if stage == "context":
            topic = (self.problem.one_liner or self.problem.title or "ops").strip()
            topic = topic.splitlines()[0].rstrip(". ")
            name = self.brand.identity.name
            return (
                f"Hi {name} — good to reconnect on {topic}. "
                "Has anything material changed in how you operate, "
                "or shall we pick up from last time?"
            )
        if stage == "pitch":
            ask = self.proposal.asks[i % len(self.proposal.asks)] if self.proposal.asks else "Would you pilot?"
            return f"{self.proposal.pitch.strip().splitlines()[0]}\nSpecifically: {ask}"
        if stage == "qa":
            return (
                "I won't promise anything outside the written proposal. "
                "Which objection should we tackle next with evidence only?"
            )
        if stage == "demo":
            return "Here is a text snapshot of the current build on your facts. What would you open first?"
        if stage == "change_round":
            allowed = ", ".join(self.proposal.change_policy.allowed)
            return (
                f"I can accept at most {self.proposal.change_policy.max_per_round} "
                f"changes from: {allowed}. What should we change?"
            )
        if stage == "close":
            qs = self.proposal.close_questions or []
            if qs:
                return "Commitment check:\n" + "\n".join(f"- {q.prompt.strip()}" for q in qs)
            return "Commitment check:\n" + "\n".join(f"- {a}" for a in self.proposal.asks)
        return "Understood — please continue."

    # ----- stages -----------------------------------------------------------

    def stage_context(self) -> None:
        missing = _missing_slots(self.sheet, self.problem.slots_needed)
        roles = self.experiment.conversation.roles
        if not missing:
            assert self.sheet is not None
            role = _role_for_turn(roles, 1)
            fy_text, model, tokens, cost = self._fybud_reply(
                stage="context",
                prompt=(
                    f"PROBLEM TOPIC: {self.problem.title}\n"
                    f"BRAND: {self.brand.identity.name}\n"
                    f"{_sheet_block(self.sheet)}\n"
                    "You are starting a short call. Greet them naturally, name the ops "
                    "topic in one plain sentence, and ask whether anything material has "
                    "changed since you last spoke. "
                    "Do NOT list channels, SKU counts, warehouses, lead times, or other "
                    "background fields. Do NOT say 'fact sheet', 'locked', or 'acknowledged'."
                ),
                instructions=(
                    "Sound like a person starting a discovery call. "
                    "Use private background only to stay grounded — never read it aloud "
                    "or enumerate locked values. Do not ask the brand to reinvent known facts."
                ),
            )
            self._record(
                stage="context",
                speaker="FyBud",
                role="interviewer",
                text=fy_text,
                model=model,
                tokens=tokens,
                cost_usd=cost,
            )
            brand_text, bmodel, btokens, bcost = self._brand_reply(
                stage="context",
                role=role,
                prompt=f"FyBud said:\n{fy_text}\nConfirm or clarify briefly.",
            )
            self._record(
                stage="context",
                speaker=f"{self.brand.identity.name} — {role}",
                role=role,
                text=brand_text,
                model=bmodel,
                tokens=btokens,
                cost_usd=bcost,
            )
            for note in _detect_drift(self.sheet, brand_text):
                self._record(
                    stage="context",
                    speaker="lab",
                    role="system",
                    text=f"DRIFT: {note}",
                    model="system",
                )
            self._ensure_pack_data()
            return

        if self.mode == "dry-run":
            self._context_fill_dry(missing)
        else:
            self._context_fill_live(missing)
        self._ensure_pack_data()

    def _context_fill_dry(self, missing: list[str]) -> None:
        roles = self.experiment.conversation.roles
        role = _role_for_turn(roles, 1)
        fy_text, model, tokens, cost = self._fybud_reply(
            stage="context",
            prompt="Ask open operating questions.",
            instructions="Dry-run interviewer.",
        )
        fy_event = self._record(
            stage="context",
            speaker="FyBud",
            role="interviewer",
            text=fy_text,
            model=model,
            tokens=tokens,
            cost_usd=cost,
        )
        brand_text, bmodel, btokens, bcost = self._brand_reply(
            stage="context",
            role=role,
            prompt=f"FyBud asked:\n{fy_text}",
        )
        self._note_brand_context_reply(brand_text)
        brand_event = self._record(
            stage="context",
            speaker=f"{self.brand.identity.name} — {role}",
            role=role,
            text=brand_text,
            model=bmodel,
            tokens=btokens,
            cost_usd=bcost,
        )
        run_turn_ids = [
            f"{self.run_id}:{self.brand.id}:{fy_event['turn']}",
            f"{self.run_id}:{self.brand.id}:{brand_event['turn']}",
        ]
        filled = _extract_slots_dry(self.brand, missing, source_turn_ids={})
        prior_turns = dict(self.sheet.source_turn_ids) if self.sheet else {}
        if self.sheet and self.sheet.slots:
            merged = {k: v for k, v in self.sheet.slots.items() if _is_filled(v)}
            for k, v in filled.slots.items():
                if _is_filled(v) and k not in merged:
                    merged[k] = v
            filled.slots = merged
            filled.evidence = {**(self.sheet.evidence or {}), **filled.evidence}
            filled.locked_slots = sorted(
                set(list(self.sheet.locked_slots or []) + [k for k, v in merged.items() if _is_filled(v)])
            )
        else:
            filled.locked_slots = sorted(k for k, v in filled.slots.items() if _is_filled(v))
        newly = [k for k, v in filled.slots.items() if _is_filled(v)]
        filled.source_turn_ids = _merge_source_turn_ids(
            prior_turns, slot_names=newly, turn_ids=run_turn_ids
        )
        filled.locked = len(_missing_slots(filled, self.problem.slots_needed)) == 0
        self._remember_run_slots(filled.slots)
        self.sheet = filled
        path = _persist_fact_sheet(
            mode=self.mode,
            library=self.library,
            run_dir=self.run_dir,
            sheet=filled,
        )
        self._record(
            stage="context",
            speaker="lab",
            role="system",
            text=(
                f"Fact sheet written and locked (run folder) at {path.name} "
                f"for slots: {', '.join(sorted(k for k, v in filled.slots.items() if _is_filled(v)))}"
            ),
            model="system",
        )

    def _context_fill_live(self, missing: list[str]) -> None:
        """Real interview ≤3 FyBud turns, then structured extract + one follow-up."""
        roles = self.experiment.conversation.roles
        run_turn_ids: list[str] = []
        askable = _askable_slots(missing)
        derived_needed = [s for s in missing if s in DERIVED_SLOTS]
        fy_instructions = (
            "You interview a fictional brand about how it operates. "
            "Ask only the provided open questions in plain language. "
            "Never mention candidate lists, numeric ranges, hint values, "
            "or internal slot field names. Keep each turn to 2–5 sentences."
        )
        focus = (self.problem.interview_focus or self.problem.summary or "").strip()

        for turn_i, chunk in enumerate(_chunk_slots(askable), start=1):
            role = _role_for_turn(roles, turn_i)
            questions = _open_questions_block(chunk)
            if not questions.strip():
                continue
            fy_input = (
                f"PROBLEM: {self.problem.title}\n"
                f"{self.problem.one_liner}\n"
                f"INTERVIEW FOCUS:\n{focus}\n"
                f"BRAND: {_identity_line(self.brand)}\n"
                f"Ask these questions naturally (do not show the slot ids):\n{questions}\n"
                f"Transcript so far:\n{self._history()}\n"
                f"This is interviewer turn {turn_i} of at most {MAX_CONTEXT_FYBUD_TURNS}."
            )
            fy_text, model, tokens, cost = self._fybud_reply(
                stage="context", prompt=fy_input, instructions=fy_instructions
            )
            fy_event = self._record(
                stage="context",
                speaker="FyBud",
                role="interviewer",
                text=fy_text,
                model=model,
                tokens=tokens,
                cost_usd=cost,
            )
            run_turn_ids.append(f"{self.run_id}:{self.brand.id}:{fy_event['turn']}")
            brand_text, bmodel, btokens, bcost = self._brand_reply(
                stage="context",
                role=role,
                private_slots=chunk,
                prompt=(
                    f"FyBud asked:\n{fy_text}\n"
                    f"Transcript:\n{self._history()}\n"
                    "Reply naturally in prose."
                ),
            )
            self._note_brand_context_reply(brand_text)
            brand_event = self._record(
                stage="context",
                speaker=f"{self.brand.identity.name} — {role}",
                role=role,
                text=brand_text,
                model=bmodel,
                tokens=btokens,
                cost_usd=bcost,
            )
            run_turn_ids.append(f"{self.run_id}:{self.brand.id}:{brand_event['turn']}")

        brand_only = _brand_context_replies(self.messages)
        values: dict[str, Any] = {}
        evidence: dict[str, str] = {}
        still: list[str] = list(askable)
        range_pending: list[str] = []

        extracted, emodel, etokens, ecost, err = self._extract_slots_live(
            slot_names=askable, brand_replies=brand_only
        )
        if err:
            self._record(
                stage="context",
                speaker="lab",
                role="system",
                text=f"extraction_failed: {err}",
                model=emodel,
                tokens=etokens,
                cost_usd=ecost,
            )
        else:
            assert extracted is not None
            self._record(
                stage="context",
                speaker="lab",
                role="system",
                text=f"Structured extraction for slots: {', '.join(askable)}",
                model=emodel,
                tokens=etokens,
                cost_usd=ecost,
            )
            values, evidence, still, range_pending = _validate_extraction(
                self.brand, askable, extracted, brand_replies=brand_only
            )
            self._remember_run_slots(values)

        still_askable = _askable_slots(still)
        if still_askable:
            role = _role_for_turn(roles, MAX_CONTEXT_FYBUD_TURNS + 1)
            range_set = set(range_pending)
            questions = _open_questions_block(
                still_askable, single_number_slots=range_set
            )
            fy_prompt = (
                f"Follow-up — these details are still unclear: {', '.join(still_askable)}.\n"
                f"Ask ONLY these open questions (no numeric min/max, no candidates):\n"
                f"{questions}\n"
                f"Transcript:\n{self._history()}"
            )
            if range_set:
                fy_prompt += (
                    "\nFor any slot where the brand previously gave a range, "
                    "explicitly ask for one typical single number."
                )
            fy_text, model, tokens, cost = self._fybud_reply(
                stage="context",
                prompt=fy_prompt,
                instructions=fy_instructions + " This is a single follow-up turn.",
            )
            fy_event = self._record(
                stage="context",
                speaker="FyBud",
                role="interviewer",
                text=fy_text,
                model=model,
                tokens=tokens,
                cost_usd=cost,
            )
            run_turn_ids.append(f"{self.run_id}:{self.brand.id}:{fy_event['turn']}")
            brand_text, bmodel, btokens, bcost = self._brand_reply(
                stage="context",
                role=role,
                private_slots=still_askable,
                prompt=(
                    f"FyBud follow-up:\n{fy_text}\n"
                    "Answer the missing points naturally in prose. "
                    "If asked for a typical number, give one number — not a range."
                ),
            )
            self._note_brand_context_reply(brand_text)
            brand_event = self._record(
                stage="context",
                speaker=f"{self.brand.identity.name} — {role}",
                role=role,
                text=brand_text,
                model=bmodel,
                tokens=btokens,
                cost_usd=bcost,
            )
            run_turn_ids.append(f"{self.run_id}:{self.brand.id}:{brand_event['turn']}")
            brand_only = _brand_context_replies(self.messages)
            extracted2, emodel, etokens, ecost, err2 = self._extract_slots_live(
                slot_names=still_askable, brand_replies=brand_only
            )
            if err2:
                self._record(
                    stage="context",
                    speaker="lab",
                    role="system",
                    text=f"extraction_failed: {err2}",
                    model=emodel,
                    tokens=etokens,
                    cost_usd=ecost,
                )
            else:
                assert extracted2 is not None
                self._record(
                    stage="context",
                    speaker="lab",
                    role="system",
                    text=f"Follow-up extraction for slots: {', '.join(still_askable)}",
                    model=emodel,
                    tokens=etokens,
                    cost_usd=ecost,
                )
                # After one follow-up, range answers collapse to midpoint (never min).
                values2, evidence2, still, _range2 = _validate_extraction(
                    self.brand,
                    still_askable,
                    extracted2,
                    brand_replies=brand_only,
                    accept_range_midpoint=True,
                )
                for k, v in values2.items():
                    if v is not None and not _is_filled(values.get(k)):
                        values[k] = v
                evidence.update(evidence2)
                self._remember_run_slots(values2)

        # Derive volatility / replenishment from brand prose — never asked directly.
        derived_vals, derived_ev = _derive_slots(self.brand, brand_only, derived_needed)
        for k, v in derived_vals.items():
            if _is_filled(v) and not _is_filled(values.get(k)):
                values[k] = v
        evidence.update(derived_ev)
        self._remember_run_slots(derived_vals)

        # Merge onto prior sheet: filled/locked slots never change.
        prior = {
            k: v
            for k, v in (self.sheet.slots if self.sheet else {}).items()
            if _is_filled(v)
        }
        prior_ev = dict(self.sheet.evidence) if self.sheet else {}
        prior_locked = list(self.sheet.locked_slots) if self.sheet else []
        prior_turns = (
            {k: list(v) for k, v in self.sheet.source_turn_ids.items()}
            if self.sheet
            else {}
        )
        for name, v in prior.items():
            if name not in prior_locked:
                prior_locked.append(name)

        newly_filled: list[str] = []
        for name in self.problem.slots_needed:
            if name in prior_locked or _is_filled(prior.get(name)):
                continue  # individually locked — never overwrite
            if _is_filled(values.get(name)):
                prior[name] = values[name]
                prior_locked.append(name)
                newly_filled.append(name)
                if name in evidence:
                    prior_ev[name] = evidence[name]
            elif name not in prior:
                prior[name] = None

        source_turn_ids = _merge_source_turn_ids(
            prior_turns, slot_names=newly_filled, turn_ids=run_turn_ids
        )

        still_needed = _missing_slots(
            FactSheet(brand_id=self.brand.id, slots=prior), self.problem.slots_needed
        )
        sheet_locked = len(still_needed) == 0
        # Keep the previous filled_at when no slot actually changed this turn.
        prior_filled_at = self.sheet.filled_at if self.sheet else None
        if newly_filled:
            filled_at = datetime.now(timezone.utc).isoformat()
        else:
            filled_at = prior_filled_at or datetime.now(timezone.utc).isoformat()
        sheet = FactSheet(
            brand_id=self.brand.id,
            slots=prior,
            evidence=prior_ev,
            locked_slots=sorted(set(prior_locked)),
            source_turn_ids=source_turn_ids,
            filled_at=filled_at,
            locked=sheet_locked,
        )
        self.sheet = sheet
        if newly_filled:
            path = _persist_fact_sheet(
                mode=self.mode,
                library=self.library,
                run_dir=self.run_dir,
                sheet=sheet,
            )
            filled_names = sorted(k for k, v in sheet.slots.items() if _is_filled(v))
            status = "fully locked" if sheet_locked else "partial (per-slot locks applied)"
            note = (
                f"Fact sheet saved ({status}) at {path.name}. "
                f"Filled/locked: {', '.join(filled_names) or 'none'}."
            )
            if still_needed:
                note += f" Still null: {', '.join(still_needed)}."
        else:
            note = (
                "Fact sheet unchanged — no new slots filled "
                f"(filled_at kept at {filled_at or 'unset'})."
            )
            if still_needed:
                note += f" Still null: {', '.join(still_needed)}."
        self._record(
            stage="context",
            speaker="lab",
            role="system",
            text=note,
            model="system",
        )

    def stage_pitch(self) -> None:
        role = _role_for_turn(self.experiment.conversation.roles, 1)
        instructions = with_proposer_honesty(
            "You are FyBud presenting a written proposal to a fictional brand. "
            "State only the written pitch. Pose the asks as questions for the brand; "
            "do not answer them. Do not promise anything listed as not included. "
            "Keep 3–6 sentences. If private brand background is provided, ground the "
            "pitch in it but never recite or list those fields aloud."
        )
        prompt = with_proposer_honesty(_proposal_pitch_block(self.proposal))
        if self.sheet:
            prompt += "\n\n" + _sheet_block(self.sheet)
        fy_text, model, tokens, cost = self._fybud_reply(
            stage="pitch", prompt=prompt, instructions=instructions, proposer=True
        )
        self._record(
            stage="pitch",
            speaker="FyBud",
            role="proposer",
            text=fy_text,
            model=model,
            tokens=tokens,
            cost_usd=cost,
        )
        brand_text, bmodel, btokens, bcost = self._brand_reply(
            stage="pitch",
            role=role,
            prompt=f"FyBud pitched:\n{fy_text}\nReact honestly as {role}.",
        )
        self._record(
            stage="pitch",
            speaker=f"{self.brand.identity.name} — {role}",
            role=role,
            text=brand_text,
            model=bmodel,
            tokens=btokens,
            cost_usd=bcost,
        )

    def stage_qa(self) -> None:
        n = self.experiment.conversation.qa_turns
        roles = self.experiment.conversation.roles
        fp = self._fingerprint_block()
        for t in range(1, n + 1):
            role = _role_for_turn(roles, t)
            brand_text, bmodel, btokens, bcost = self._brand_reply(
                stage="qa",
                role=role,
                prompt=(
                    f"Q&A turn {t}/{n}. Proposal on the table:\n"
                    f"{_proposal_pitch_block(self.proposal)}\n"
                    f"{fp}"
                    f"Transcript:\n{self._history()}\n"
                    f"Ask an objection or clarifying question as {role}."
                ),
            )
            self._record(
                stage="qa",
                speaker=f"{self.brand.identity.name} — {role}",
                role=role,
                text=brand_text,
                model=bmodel,
                tokens=btokens,
                cost_usd=bcost,
            )
            fy_text, model, tokens, cost = self._fybud_reply(
                stage="qa",
                prompt=with_proposer_honesty(
                    f"{_proposal_pitch_block(self.proposal)}\n"
                    f"{fp}"
                    f"Transcript:\n{self._history()}\n"
                    "Reply to the latest brand question. Stay inside the proposal. "
                    "The asks are questions for the brand — do not answer them."
                ),
                instructions=with_proposer_honesty(
                    "You are FyBud in discovery Q&A. Answer from the proposal file only. "
                    "The asks are questions for the brand — do not answer them yourself. "
                    "Do not promise items in not_included. 2–5 sentences."
                ),
                proposer=True,
            )
            self._record(
                stage="qa",
                speaker="FyBud",
                role="proposer",
                text=fy_text,
                model=model,
                tokens=tokens,
                cost_usd=cost,
            )

    def _app_snapshot(self) -> tuple[str, int]:
        """Run the proposal demo app on this brand's pack data. Returns (text, tokens)."""
        from lab.core.snapshot import capture_brand_snapshot, estimate_tokens

        if self.pack is None:
            text = "No demo app for this problem."
            return text, estimate_tokens(text)
        data_dir = self.data_dir or self._pack_data_dir()
        if not Path(data_dir).is_dir():
            text = f"Demo snapshot skipped — no brand data at {data_dir}."
            return text, estimate_tokens(text)
        return capture_brand_snapshot(self.pack.default_demo_app(), data_dir)

    def stage_demo(self) -> None:
        snapshot, snap_tokens = self._app_snapshot()
        self._record(
            stage="demo",
            speaker="lab",
            role="system",
            text=snapshot,
            model="system",
            snapshot_tokens=snap_tokens,
        )
        fy_text, model, tokens, cost = self._fybud_reply(
            stage="demo",
            prompt=with_proposer_honesty(
                snapshot + "\nInvite a candid reaction to this snapshot."
            ),
            instructions=with_proposer_honesty(
                "You are FyBud demoing a text snapshot of the running demo app "
                "for this brand. Use only the tabs, metrics, rows, and cards in "
                "the snapshot. Do not invent screens or figures that are not listed."
            ),
            proposer=True,
        )
        self._record(
            stage="demo",
            speaker="FyBud",
            role="proposer",
            text=fy_text,
            model=model,
            tokens=tokens,
            cost_usd=cost,
        )
        role = _role_for_turn(self.experiment.conversation.roles, 1)
        brand_text, bmodel, btokens, bcost = self._brand_reply(
            stage="demo",
            role=role,
            prompt=f"Demo snapshot:\n{snapshot}\nFyBud:\n{fy_text}\nReact as {role}.",
        )
        self._record(
            stage="demo",
            speaker=f"{self.brand.identity.name} — {role}",
            role=role,
            text=brand_text,
            model=bmodel,
            tokens=btokens,
            cost_usd=bcost,
        )

    def _latest_snapshot_text(self) -> str:
        for message in reversed(self.messages):
            if message.get("stage") != "demo" or message.get("role") != "system":
                continue
            text = message.get("text") or ""
            if text.startswith("LAYOUT") or "tabs:" in text:
                return text
        text, _tokens = self._app_snapshot()
        return text

    def _score_change_round(self, reaction: str) -> tuple[int, str, int, float]:
        """Score the change-round reaction on its own. Never reuse the pilot score."""
        if self.mode == "dry-run" or self.client is None:
            return score_change_reaction(reaction), "dry-run", 0, 0.0
        try:
            parsed, tin, tout, cost = live_parse(
                self.client,
                model=self.experiment.run.interviewer_model,
                instructions=with_proposer_honesty(
                    "Score only the brand's reaction to the described changes, "
                    "as an integer from 1 to 5. This is not the round-1 pilot score. "
                    "1 means they reject the change, 5 means they would pilot it."
                ),
                input_text=reaction,
                text_format=ChangeRoundScore,
                max_output=200,
                meter=self.meter,
                reasoning_effort="minimal",
            )
            score = min(5, max(1, int(parsed.score)))
            return score, self.experiment.run.interviewer_model, tin + tout, cost
        except Exception:
            return score_change_reaction(reaction), "heuristic", 0, 0.0

    def _draft_change_descriptions(
        self,
        *,
        accepted: list[str],
        declined: list[str],
        snapshot: str,
        brand_text: str,
        max_per_round: int,
    ) -> tuple[list[dict[str, str]], str, int, float, list[str]]:
        """Ask the proposer for descriptions. Retry once. Return still-failed ids.

        Live never fills a gap with the template.
        """

        def once() -> tuple[list[dict[str, str]], str, int, float]:
            prompt, instructions = change_description_prompts(
                accepted=accepted,
                declined=declined,
                snapshot=snapshot,
                brand_text=brand_text,
                max_per_round=max_per_round,
            )
            drafted, model, tokens, cost = self._fybud_reply(
                stage="change_round",
                prompt=prompt,
                instructions=instructions,
                proposer=True,
            )
            parsed = coerce_change_descriptions(
                drafted,
                accepted,
                snapshot,
                brand_text=brand_text,
                allow_template_fallback=False,
            )
            return parsed, model, tokens, cost

        def usable_index(parsed: list[dict[str, str]]) -> dict[str, dict[str, str]]:
            found: dict[str, dict[str, str]] = {}
            for desc in parsed:
                change = str(desc.get("change") or "")
                if change not in accepted or change in found:
                    continue
                if description_sentence_usable(str(desc.get("sentence") or ""), change, snapshot):
                    found[change] = desc
            return found

        parsed, model, tokens, cost = once()
        usable = usable_index(parsed)
        missing = [change for change in accepted if change not in usable]
        if missing:
            parsed2, model2, tokens2, cost2 = once()
            tokens += tokens2
            cost += cost2
            model = model2
            for change, desc in usable_index(parsed2).items():
                if change not in usable:
                    usable[change] = desc
            missing = [change for change in accepted if change not in usable]
        descriptions = [usable[change] for change in accepted if change in usable]
        return descriptions, model, tokens, cost, missing

    def _log_description_failed(self, change: str, sentence: str) -> None:
        self.events.emit(
            {
                "event": "description_failed",
                "run_id": self.run_id,
                "brand_id": self.brand.id,
                "stage": "change_round",
                "change": change,
                "text": sentence,
            }
        )

    def stage_change_round(self) -> None:
        rounds = max(1, self.experiment.conversation.change_rounds)
        policy = self.proposal.change_policy
        fp = self._fingerprint_block()
        snapshot = self._latest_snapshot_text()
        for r in range(1, rounds + 1):
            role = _role_for_turn(self.experiment.conversation.roles, r)
            fy_text, model, tokens, cost = self._fybud_reply(
                stage="change_round",
                prompt=with_proposer_honesty(
                    f"{_proposal_pitch_block(self.proposal)}\n"
                    f"{fp}"
                    f"Change round {r}/{rounds}. Invite requests within policy. "
                    f"You may accept at most {policy.max_per_round} of: "
                    f"{', '.join(policy.allowed)}."
                ),
                instructions=with_proposer_honesty(
                    "You are FyBud opening a change round. Invite the brand to request "
                    "changes. You may accept only change_policy.allowed, and at most "
                    f"{policy.max_per_round} this round. Do not describe changes as "
                    "already done in this opening turn."
                ),
                proposer=True,
            )
            self._record(
                stage="change_round",
                speaker="FyBud",
                role="proposer",
                text=fy_text,
                model=model,
                tokens=tokens,
                cost_usd=cost,
            )
            brand_text, bmodel, btokens, bcost = self._brand_reply(
                stage="change_round",
                role=role,
                prompt=(
                    f"SNAPSHOT:\n{snapshot}\nFyBud:\n{fy_text}\n{fp}"
                    f"Request concrete changes as {role}."
                ),
            )
            self._record(
                stage="change_round",
                speaker=f"{self.brand.identity.name} — {role}",
                role=role,
                text=brand_text,
                model=bmodel,
                tokens=btokens,
                cost_usd=bcost,
            )
            feature_asks: list[str] = []
            describe_text = brand_text
            if self.mode != "dry-run":
                feature_asks, describe_text = partition_change_asks(
                    brand_text, list(policy.allowed)
                )
            accepted, declined = select_changes(
                describe_text, list(policy.allowed), policy.max_per_round
            )
            accepted = accepted[: policy.max_per_round]
            if not accepted and policy.allowed and self.mode == "dry-run":
                accepted = list(policy.allowed[:1])
            descriptions: list[dict[str, str]] = []
            desc_model = "dry-run"
            desc_tokens = 0
            desc_cost = 0.0
            failed_descriptions: list[str] = []
            if self.mode == "dry-run":
                # Template only for dry-run — live always asks the proposer model.
                descriptions = [
                    {
                        "change": item,
                        "sentence": concrete_change_sentence(item, snapshot),
                        "ask": brand_text,
                    }
                    for item in accepted
                ]
            elif accepted:
                (
                    descriptions,
                    desc_model,
                    desc_tokens,
                    desc_cost,
                    failed_descriptions,
                ) = self._draft_change_descriptions(
                    accepted=list(accepted),
                    declined=list(declined),
                    snapshot=snapshot,
                    brand_text=describe_text,
                    max_per_round=policy.max_per_round,
                )
                for change in failed_descriptions:
                    if change in accepted:
                        accepted.remove(change)
                    if change not in declined:
                        declined.append(change)
                    sentence = description_failed_sentence(change)
                    self._log_description_failed(change, sentence)
            sentences = [item["sentence"] for item in descriptions]
            response = " ".join(sentences).strip()
            for change in failed_descriptions:
                response = f"{response} {description_failed_sentence(change)}".strip()
            for ask in feature_asks:
                response = f"{response} {feature_decline_sentence(ask)}".strip()
            policy_deferred = [item for item in declined if item not in failed_descriptions]
            if policy_deferred:
                extra = "Deferred this round: " + ", ".join(policy_deferred) + "."
                response = f"{response} {extra}".strip()
            elif not response:
                response = "Nothing accepted this round."
            self._record(
                stage="change_round",
                speaker="FyBud",
                role="proposer",
                text=response,
                model=desc_model,
                tokens=desc_tokens,
                cost_usd=desc_cost,
            )
            react, rmodel, rtokens, rcost = self._brand_reply(
                stage="change_round",
                role=role,
                prompt=(
                    f"FyBud described these changes as live:\n{response}\n"
                    f"React as {role} as if they are live on your snapshot."
                ),
            )
            self._record(
                stage="change_round",
                speaker=f"{self.brand.identity.name} — {role}",
                role=role,
                text=react,
                model=rmodel,
                tokens=rtokens,
                cost_usd=rcost,
            )
            score, score_model, score_tokens, score_cost = self._score_change_round(react)
            self._change_round_scores.append(score)
            self._record(
                stage="change_round",
                speaker="lab",
                role="system",
                text=f"change_round_score: {score}",
                model=score_model,
                tokens=score_tokens,
                cost_usd=score_cost,
            )
            described = " ".join(sentences).strip()
            presentation_text = describe_text if feature_asks else brand_text
            if accepted or descriptions or not feature_asks:
                self.change_requests.append(
                    {
                        "schema": PER_REQUEST_SCHEMA,
                        "type": "change",
                        "brand_id": self.brand.id,
                        "round": r,
                        "request_text": presentation_text,
                        "quote": presentation_text,
                        "accepted": accepted,
                        "declined": declined,
                        "descriptions": descriptions,
                        "described_change": described,
                        "described_as": response,
                        "reaction": react,
                        "change_round_score": score,
                        "decision": "accepted" if accepted else "declined",
                        "mode": self.mode,
                    }
                )
            for ask in feature_asks:
                decline = feature_decline_sentence(ask)
                self.change_requests.append(
                    {
                        "schema": PER_REQUEST_SCHEMA,
                        "type": "feature_request",
                        "brand_id": self.brand.id,
                        "round": r,
                        "request_text": ask,
                        "quote": ask,
                        "change": "",
                        "accepted": [],
                        "declined": [],
                        "descriptions": [],
                        "described_change": decline,
                        "described_as": decline,
                        "reaction": react,
                        "change_round_score": score,
                        "decision": "declined",
                        "mode": self.mode,
                    }
                )

    def stage_close(self) -> None:
        questions = self.proposal.close_questions
        if questions:
            q_block = "\n".join(f"- ({q.id}) {q.prompt.strip()}" for q in questions)
        else:
            q_block = "\n".join(f"- {a}" for a in self.proposal.asks) or "- Would you pilot?"
        fy_text, model, tokens, cost = self._fybud_reply(
            stage="close",
            prompt=with_proposer_honesty(
                f"{_proposal_pitch_block(self.proposal)}\n"
                f"Ask these commitment questions:\n{q_block}"
            ),
            instructions=with_proposer_honesty(
                "You are FyBud closing the conversation. Ask the commitment questions "
                "exactly; do not answer them and do not soft-pedal a 'no'."
            ),
            proposer=True,
        )
        self._record(
            stage="close",
            speaker="FyBud",
            role="proposer",
            text=fy_text,
            model=model,
            tokens=tokens,
            cost_usd=cost,
        )
        role = _role_for_turn(self.experiment.conversation.roles, 1)
        brand_text, bmodel, btokens, bcost = self._brand_reply(
            stage="close",
            role=role,
            prompt=f"Commitment questions:\n{q_block}\nFyBud:\n{fy_text}\nAnswer each in character.",
        )
        self._record(
            stage="close",
            speaker=f"{self.brand.identity.name} — {role}",
            role=role,
            text=brand_text,
            model=bmodel,
            tokens=btokens,
            cost_usd=bcost,
        )
        if self.mode == "dry-run":
            answers = dry_run_close_answers(brand_text)
        else:
            answers = parse_close_answers(brand_text, questions=questions)
            if self.client is not None and questions:
                try:
                    parsed, tin, tout, pcost = live_parse(
                        self.client,
                        model=self.experiment.run.interviewer_model,
                        instructions=(
                            "Extract the brand's answers to the commitment questions. "
                            "pilot_score is an integer 1–5. "
                            "commit_time_and_data is exactly yes, no, or conditional. "
                            "price_reaction is their price wording; price_amount is a "
                            "currency amount only if they stated one, else null. "
                            "data_wont_share and top_objection are short phrases."
                        ),
                        input_text=brand_text,
                        text_format=CloseAnswers,
                        max_output=400,
                        meter=self.meter,
                        reasoning_effort="minimal",
                    )
                    assert isinstance(parsed, CloseAnswers)
                    commit = (parsed.commit_time_and_data or "").strip().lower()
                    if commit not in ("yes", "no", "conditional"):
                        if "yes" in commit:
                            commit = "yes"
                        elif "no" in commit:
                            commit = "no"
                        else:
                            commit = "conditional"
                    score = min(5, max(1, int(parsed.pilot_score)))
                    answers.update(
                        {
                            "pilot_score": score,
                            "commit_time_and_data": commit,
                            "price_reaction": (parsed.price_reaction or "").strip() or None,
                            "data_wont_share": (parsed.data_wont_share or "").strip() or None,
                            "top_objection": (parsed.top_objection or "").strip() or None,
                            "raw_text": brand_text,
                        }
                    )
                    amount = (parsed.price_amount or "").strip()
                    if amount:
                        answers["price_amount"] = amount
                    self._record(
                        stage="close",
                        speaker="lab",
                        role="system",
                        text=f"close answers parsed (pilot_score={score})",
                        model=self.experiment.run.interviewer_model,
                        tokens=tin + tout,
                        cost_usd=pcost,
                    )
                except Exception as e:  # noqa: BLE001 — keep heuristic parse
                    self._record(
                        stage="close",
                        speaker="lab",
                        role="system",
                        text=f"close parse fell back to heuristics: {e}",
                        model="system",
                    )
        self.close_payload = {
            "brand_id": self.brand.id,
            "brand_name": self.brand.identity.name,
            "answers": answers,
            "change_round_score": (
                self._change_round_scores[-1] if self._change_round_scores else None
            ),
            "questions": [
                {"id": q.id, "prompt": q.prompt} for q in questions
            ]
            if questions
            else [{"id": f"ask_{i}", "prompt": a} for i, a in enumerate(self.proposal.asks)],
        }

    def run(self) -> dict[str, Any]:
        if self.pack is None:
            self._record(
                stage="context",
                speaker="lab",
                role="system",
                text=(
                    "Talk-only problem (pack: null) — no synthetic data and "
                    "no demo stage for this run."
                ),
                model="system",
            )
        dispatch = {
            "context": self.stage_context,
            "pitch": self.stage_pitch,
            "qa": self.stage_qa,
            "demo": self.stage_demo,
            "change_round": self.stage_change_round,
            "close": self.stage_close,
        }
        for stage in self.stages:
            fn = dispatch.get(stage)
            if fn is None:
                raise SessionError(f"No handler for stage {stage!r}")
            print(f"  [{self.brand.id}] stage={stage}")
            fn()

        brand_dir = self.run_dir / "brands" / self.brand.id
        brand_dir.mkdir(parents=True, exist_ok=True)
        transcript_lines = [
            f"# Transcript — {self.brand.identity.name} ({self.brand.id})",
            f"Run: `{self.run_id}`",
            "",
        ]
        for m in self.messages:
            transcript_lines.append(
                f"## [{m['stage']}] turn {m['turn']} — {m['speaker']} ({m['role']})"
            )
            transcript_lines.append("")
            transcript_lines.append(m["text"])
            transcript_lines.append("")
        (brand_dir / "transcript.md").write_text(
            "\n".join(transcript_lines), encoding="utf-8"
        )
        # Also mirror under transcripts/ for familiarity with the old lab layout.
        transcripts_dir = self.run_dir / "transcripts"
        transcripts_dir.mkdir(exist_ok=True)
        (transcripts_dir / f"{self.brand.id}_{self.brand.identity.name}.md").write_text(
            "\n".join(transcript_lines), encoding="utf-8"
        )
        if self.close_payload is not None:
            _write_json(brand_dir / "close.json", self.close_payload)
        if self.change_requests:
            _write_json(brand_dir / "change_requests.json", self.change_requests)
        return {
            "brand_id": self.brand.id,
            "turns": self.turn,
            "stages": self.stages,
            "fact_sheet_locked": bool(self.sheet and self.sheet.locked),
        }


# --- experiment runner ------------------------------------------------------


def resolve_experiment_path(raw: str | Path) -> Path:
    path = Path(raw)
    if path.is_file():
        return path.resolve()
    candidates = [
        Path.cwd() / path,
        LAB_ROOT / path,
        LAB_ROOT / "experiments" / path,
    ]
    for c in candidates:
        if c.is_file():
            return c.resolve()
    raise SessionError(
        f"Experiment file not found: {raw}. Tried: "
        + ", ".join(str(c) for c in candidates)
    )


def _select_brands(library: Library, experiment: ExperimentConfig) -> list[BrandEntry]:
    wanted = experiment.brand_ids()
    if not wanted and isinstance(experiment.brands, BrandsRef) and experiment.brands.mix:
        mix = library.mixes.get(experiment.brands.mix)
        if mix is None:
            raise SessionError(
                f"Experiment references mix {experiment.brands.mix!r}, "
                "but that mix file is not in the library"
            )
        wanted = list(mix.brand_ids)
    if not wanted:
        raise SessionError("Experiment lists no brand ids (set brands.ids or brands.mix)")
    by_id = {b.id: b for b in library.roster.brands}
    missing = [bid for bid in wanted if bid not in by_id]
    if missing:
        raise SessionError("Unknown brand id(s) in experiment: " + ", ".join(missing))
    return [by_id[bid] for bid in wanted]


def run_experiment(
    experiment_path: str | Path,
    *,
    library_root: Path | None = None,
) -> Path:
    path = resolve_experiment_path(experiment_path)
    experiment = load_experiment(path)
    try:
        library = load_library(library_root)
    except LibraryError as e:
        raise SessionError(str(e)) from e

    if experiment.problem not in library.problems:
        raise SessionError(
            f"Experiment problem {experiment.problem!r} not found in library/problems/"
        )
    if experiment.proposal not in library.proposals:
        raise SessionError(
            f"Experiment proposal {experiment.proposal!r} not found in library/proposals/"
        )
    problem = library.problems[experiment.problem]
    proposal = library.proposals[experiment.proposal]
    brands = _select_brands(library, experiment)

    mode = experiment.run.mode
    if mode not in ("dry-run", "live"):
        raise SessionError(f"run.mode must be 'dry-run' or 'live' (got {mode!r})")

    client = None
    if mode == "live":
        import os

        from dotenv import load_dotenv
        from openai import OpenAI

        load_dotenv(LAB_ROOT / ".env", override=True)
        key = (os.environ.get("OPENAI_API_KEY", "") or "").strip()
        if not key or key.startswith("replace_") or not key.startswith("sk-"):
            raise SessionError("Set a valid OPENAI_API_KEY in lab/.env before live mode")
        client = OpenAI(api_key=key, timeout=100, max_retries=2)

    exp_dir = path.parent
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    run_id = f"{stamp}_{mode}_{len(brands)}brands"
    run_dir = exp_dir / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    meter = BudgetMeter(experiment.run.budget_usd)
    events = EventLog(run_dir / "events.jsonl")
    stages = experiment.active_stages()

    meta = {
        "run_id": run_id,
        "experiment": experiment.model_dump(),
        "experiment_path": str(path),
        "problem": problem.id,
        "proposal": proposal.id,
        "brand_ids": [b.id for b in brands],
        "stages": stages,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "state": "running",
    }
    _write_json(run_dir / "experiment.json", meta)

    results: list[dict[str, Any]] = []
    errors: list[str] = []

    def _run_one(brand: BrandEntry) -> dict[str, Any]:
        session = BrandSession(
            run_id=run_id,
            run_dir=run_dir,
            brand=brand,
            problem=problem,
            proposal=proposal,
            library=library,
            experiment=experiment,
            meter=meter,
            events=events,
            client=client,
        )
        return session.run()

    workers = min(experiment.run.max_parallel, 5, len(brands))
    print(
        f"Run {run_id}: {len(brands)} brands, stages={stages}, "
        f"mode={mode}, parallel={workers}"
    )
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_run_one, b): b.id for b in brands}
        for fut in as_completed(futures):
            bid = futures[fut]
            try:
                results.append(fut.result())
                print(f"  done {bid}")
            except Exception as e:  # noqa: BLE001 — surface per-brand failure, continue others
                errors.append(f"{bid}: {e}")
                print(f"  FAILED {bid}: {e}")

    # Merge per-brand change requests
    all_changes: list[dict[str, Any]] = []
    closes: list[dict[str, Any]] = []
    for brand in brands:
        bdir = run_dir / "brands" / brand.id
        cr = bdir / "change_requests.json"
        if cr.is_file():
            all_changes.extend(json.loads(cr.read_text(encoding="utf-8")))
        cl = bdir / "close.json"
        if cl.is_file():
            closes.append(json.loads(cl.read_text(encoding="utf-8")))
    if all_changes:
        _write_json(run_dir / "change_requests.json", all_changes)
    if closes:
        _write_json(run_dir / "close.json", closes)

    meta["state"] = "failed" if errors and not results else "completed"
    meta["errors"] = errors
    meta["results"] = results
    meta["usage"] = meter.snapshot()
    _write_json(run_dir / "experiment.json", meta)
    _write_json(run_dir / "usage.json", meter.snapshot())

    if errors and not results:
        raise SessionError("Experiment failed for all brands: " + "; ".join(errors))
    return run_dir
