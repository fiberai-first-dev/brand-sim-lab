"""Generic brand-conversation session engine.

Stages are switched on by experiment.yaml. Prompts are assembled from library
YAML only — this module must not embed problem-domain wording.
"""
from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, ValidationError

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
from .llm import BudgetMeter, live_call

LAB_ROOT = Path(__file__).resolve().parents[1]
ALL_STAGES = ("context", "pitch", "qa", "demo", "change_round", "close")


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


def _missing_slots(sheet: FactSheet | None, needed: list[str]) -> list[str]:
    if sheet is None:
        return list(needed)
    return [s for s in needed if s not in sheet.slots or sheet.slots[s] in (None, "", [])]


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


def _describe_slots_for_prompt(brand: BrandEntry, slot_names: list[str]) -> str:
    lines = []
    for name in slot_names:
        slot = getattr(brand.slots, name)
        if isinstance(slot, CandidateSlot):
            bounds = ""
            if slot.min is not None or slot.max is not None:
                bounds = f" (pick about {slot.min or 1}–{slot.max or len(slot.candidates)})"
            lines.append(
                f"- {name}{bounds}: candidates = {', '.join(slot.candidates)}"
            )
        elif isinstance(slot, NumericSlot):
            hint = f", hint={slot.hint}" if slot.hint is not None else ""
            lines.append(f"- {name}: allowed range [{slot.min}, {slot.max}]{hint}")
    return "\n".join(lines)


def _sheet_block(sheet: FactSheet) -> str:
    payload = yaml.safe_dump(sheet.slots, sort_keys=False, allow_unicode=True).strip()
    return "What you've told FyBud so far (locked fact sheet):\n" + payload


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


def _demo_snapshot_from_library(proposal: ProposalSpec, sheet: FactSheet | None) -> str:
    """Talk-only demo text built from the proposal file (no pack required)."""
    surfaces = "\n".join(f"- {s}" for s in proposal.diagnosis_surfaces) or "- (none listed)"
    caps = "\n".join(
        f"- {c.id} {c.name}: {c.summary.strip()}" for c in proposal.capabilities
    )
    ui = proposal.default_ui_config or {}
    tabs = ui.get("tab_order") or []
    tab_line = " → ".join(str(t) for t in tabs) if tabs else "(not specified)"
    facts = ""
    if sheet and sheet.slots:
        facts = "\nBrand facts used for this snapshot:\n" + yaml.safe_dump(
            sheet.slots, sort_keys=False, allow_unicode=True
        )
    return (
        f"PRODUCT DEMO SNAPSHOT — {proposal.title}\n"
        f"{proposal.metric_clarification.strip()}\n\n"
        f"Diagnosis surfaces:\n{surfaces}\n\n"
        f"Capabilities in this build:\n{caps}\n\n"
        f"UI landing: {ui.get('landing_tab', '(default)')}\n"
        f"Tab order: {tab_line}\n"
        f"Not included: {', '.join(proposal.not_included) or 'n/a'}\n"
        f"{facts}"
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
    brand: BrandEntry, missing: list[str], source_turn_ids: list[str]
) -> FactSheet:
    slots = {name: _slot_hint_value(brand, name) for name in missing}
    # Keep any already-known values if we were partial (shouldn't happen often)
    return FactSheet(
        brand_id=brand.id,
        slots=slots,
        source_turn_ids=source_turn_ids,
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
        self.stages = experiment.active_stages()
        self.messages: list[dict[str, Any]] = []
        # Dry-run never reads/writes library fact sheets — canned fill stays in the run folder.
        if self.mode == "dry-run":
            self.sheet = None
        else:
            self.sheet = _load_fact_sheet(
                _library_fact_sheet_path(library, brand.id), brand.id
            )
        self.turn = 0
        self.close_payload: dict[str, Any] | None = None
        self.change_requests: list[dict[str, Any]] = []
        self._dry_counters: dict[str, int] = {}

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

    def _brand_reply(self, *, stage: str, role: str, prompt: str) -> tuple[str, str, int, float]:
        if self.mode == "dry-run":
            text = self._canned_brand(stage=stage, role=role)
            return text, "dry-run", 0, 0.0
        assert self.client is not None
        instructions = (
            f"You are the {role} of {self.brand.identity.name}.\n"
            f"{_identity_line(self.brand)}\n"
            f"{_persona_block(self.brand)}\n"
            "Answer in 2–5 concrete sentences. This is a fictional brand."
        )
        if self.sheet:
            instructions += "\n\n" + _sheet_block(self.sheet)
        text, tin, tout, cost = live_call(
            self.client,
            model=self.experiment.run.brand_model,
            instructions=instructions,
            input_text=prompt,
            max_output=700,
            meter=self.meter,
        )
        return text, self.experiment.run.brand_model, tin + tout, cost

    def _fybud_reply(self, *, stage: str, prompt: str, instructions: str) -> tuple[str, str, int, float]:
        if self.mode == "dry-run":
            text = self._canned_fybud(stage=stage)
            return text, "dry-run", 0, 0.0
        assert self.client is not None
        text, tin, tout, cost = live_call(
            self.client,
            model=self.experiment.run.interviewer_model,
            instructions=instructions,
            input_text=prompt,
            max_output=700,
            meter=self.meter,
        )
        return text, self.experiment.run.interviewer_model, tin + tout, cost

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
            allowed = self.proposal.change_policy.allowed
            ask = allowed[i % len(allowed)] if allowed else "layout"
            return f"Please adjust {ask} so the first screen shows our highest-priority items."
        if stage == "close":
            return (
                "Pilot score 3/5. Maybe on time-and-data if the pilot is one channel. "
                "Price: low four figures local currency. We won't share customer PII. "
                "Top objection: disruption risk and unclear owner bandwidth."
            )
        return f"[{name}] Acknowledged."

    def _canned_fybud(self, *, stage: str) -> str:
        i = self._dry_index(f"fybud:{stage}")
        if stage == "context":
            focus = (self.problem.interview_focus or self.problem.summary or "").strip()
            head = focus.splitlines()[0].rstrip(". ") if focus else self.problem.title
            return (
                f"Thanks — focusing on: {head}. "
                "Please confirm the open operating details in your own words."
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
        role = _role_for_turn(self.experiment.conversation.roles, 1)
        if missing:
            slot_prompt = _describe_slots_for_prompt(self.brand, missing)
            fy_instructions = (
                "You interview a fictional brand to fill missing operating slots "
                "for this problem. Use only the problem card text. Do not invent "
                "capabilities. Ask for the missing slots in plain language."
            )
            fy_input = (
                f"PROBLEM: {self.problem.title}\n"
                f"{self.problem.one_liner}\n"
                f"INTERVIEW FOCUS:\n{self.problem.interview_focus or self.problem.summary}\n"
                f"BRAND: {_identity_line(self.brand)}\n"
                f"MISSING SLOTS:\n{slot_prompt}\n"
                "Ask the brand to answer these slots now."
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
            brand_text, bmodel, btokens, bcost = self._brand_reply(
                stage="context",
                role=role,
                prompt=(
                    f"FyBud asked:\n{fy_text}\n"
                    f"Answer the missing slots:\n{slot_prompt}\n"
                    f"Transcript:\n{self._history()}"
                ),
            )
            brand_event = self._record(
                stage="context",
                speaker=f"{self.brand.identity.name} — {role}",
                role=role,
                text=brand_text,
                model=bmodel,
                tokens=btokens,
                cost_usd=bcost,
            )
            # Dry-run (and live fallback): fill from roster hints / ranges.
            # Live structured extraction can replace this later without changing the stage contract.
            filled = _extract_slots_dry(
                self.brand,
                missing,
                source_turn_ids=[
                    f"{self.run_id}:{self.brand.id}:{fy_event['turn']}",
                    f"{self.run_id}:{self.brand.id}:{brand_event['turn']}",
                ],
            )
            if self.sheet and self.sheet.slots:
                merged = dict(self.sheet.slots)
                merged.update(filled.slots)
                filled.slots = merged
            self.sheet = filled
            path = _persist_fact_sheet(
                mode=self.mode,
                library=self.library,
                run_dir=self.run_dir,
                sheet=filled,
            )
            where = "run folder" if self.mode == "dry-run" else "library"
            self._record(
                stage="context",
                speaker="lab",
                role="system",
                text=(
                    f"Fact sheet written and locked ({where}) at {path.name} "
                    f"for slots: {', '.join(sorted(filled.slots))}"
                ),
                model="system",
            )
        else:
            assert self.sheet is not None
            fy_text, model, tokens, cost = self._fybud_reply(
                stage="context",
                prompt=(
                    f"PROBLEM: {self.problem.title}\n"
                    f"{_sheet_block(self.sheet)}\n"
                    "Acknowledge the locked facts and ask only for confirmation, not reinvention."
                ),
                instructions=(
                    "You already have a locked fact sheet. Ground the conversation in it. "
                    "Do not ask the brand to reinvent filled slots."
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
                prompt=f"FyBud said:\n{fy_text}\n{_sheet_block(self.sheet)}\nConfirm or clarify briefly.",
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

    def stage_pitch(self) -> None:
        role = _role_for_turn(self.experiment.conversation.roles, 1)
        instructions = (
            "You are FyBud presenting a written proposal to a fictional brand. "
            "Use only the proposal pitch and asks. Do not promise anything listed "
            "as not included. Keep 3–6 sentences."
        )
        prompt = _proposal_pitch_block(self.proposal)
        if self.sheet:
            prompt += "\n\n" + _sheet_block(self.sheet)
        fy_text, model, tokens, cost = self._fybud_reply(
            stage="pitch", prompt=prompt, instructions=instructions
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
        for t in range(1, n + 1):
            role = _role_for_turn(roles, t)
            brand_text, bmodel, btokens, bcost = self._brand_reply(
                stage="qa",
                role=role,
                prompt=(
                    f"Q&A turn {t}/{n}. Proposal on the table:\n"
                    f"{_proposal_pitch_block(self.proposal)}\n"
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
                prompt=(
                    f"{_proposal_pitch_block(self.proposal)}\n"
                    f"Transcript:\n{self._history()}\n"
                    "Reply to the latest brand question. Stay inside the proposal."
                ),
                instructions=(
                    "You are FyBud in discovery Q&A. Answer from the proposal file only. "
                    "Do not promise items in not_included. 2–5 sentences."
                ),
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

    def stage_demo(self) -> None:
        snapshot = _demo_snapshot_from_library(self.proposal, self.sheet)
        self._record(
            stage="demo",
            speaker="lab",
            role="system",
            text=snapshot,
            model="system",
        )
        fy_text, model, tokens, cost = self._fybud_reply(
            stage="demo",
            prompt=snapshot + "\nInvite a candid reaction to this snapshot.",
            instructions=(
                "You are FyBud demoing a text snapshot built from the proposal file. "
                "Do not invent screens that are not described."
            ),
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

    def stage_change_round(self) -> None:
        rounds = max(1, self.experiment.conversation.change_rounds)
        policy = self.proposal.change_policy
        for r in range(1, rounds + 1):
            role = _role_for_turn(self.experiment.conversation.roles, r)
            fy_text, model, tokens, cost = self._fybud_reply(
                stage="change_round",
                prompt=(
                    f"{_proposal_pitch_block(self.proposal)}\n"
                    f"Change round {r}/{rounds}. Invite requests within policy."
                ),
                instructions=(
                    "You are FyBud running a change round. Only accept changes in "
                    "change_policy.allowed, and at most max_per_round."
                ),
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
                prompt=f"FyBud:\n{fy_text}\nRequest concrete changes as {role}.",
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
            # Accept first matching allowed token found in the brand ask.
            accepted: list[str] = []
            declined: list[str] = []
            low = brand_text.lower()
            for item in policy.allowed:
                token = item.replace("_", " ").lower()
                if token in low or item.lower() in low:
                    if len(accepted) < policy.max_per_round:
                        accepted.append(item)
                    else:
                        declined.append(item)
            if not accepted and policy.allowed:
                # Dry-run always accepts one concrete description so artifacts aren't empty.
                accepted = [policy.allowed[0]]
            response = (
                "Accepted (described as live for this reaction): "
                + ", ".join(accepted)
                + ". "
            )
            if declined:
                response += "Declined / deferred: " + ", ".join(declined) + "."
            else:
                response += "Nothing else accepted this round."
            self._record(
                stage="change_round",
                speaker="FyBud",
                role="proposer",
                text=response,
                model="dry-run" if self.mode == "dry-run" else model,
            )
            react, rmodel, rtokens, rcost = self._brand_reply(
                stage="change_round",
                role=role,
                prompt=f"FyBud applied/described: {response}\nReact as if these changes are live.",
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
            self.change_requests.append(
                {
                    "brand_id": self.brand.id,
                    "round": r,
                    "request_text": brand_text,
                    "accepted": accepted,
                    "declined": declined,
                    "described_as": response,
                    "reaction": react,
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
            prompt=(
                f"{_proposal_pitch_block(self.proposal)}\n"
                f"Ask these commitment questions:\n{q_block}"
            ),
            instructions=(
                "You are FyBud closing the conversation. Ask the commitment questions "
                "exactly; do not soft-pedal a 'no'."
            ),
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
        answers: dict[str, Any] = {"raw_text": brand_text}
        if self.mode == "dry-run":
            answers.update(
                {
                    "pilot_score": 3,
                    "commit_time_and_data": "maybe",
                    "price_reaction": "low four figures local currency",
                    "data_wont_share": "customer PII",
                    "top_objection": "disruption risk and unclear owner bandwidth",
                }
            )
        else:
            # Live mode keeps raw text; structured parse can be added later.
            for q in questions:
                answers[q.id] = None
        self.close_payload = {
            "brand_id": self.brand.id,
            "brand_name": self.brand.identity.name,
            "answers": answers,
            "questions": [
                {"id": q.id, "prompt": q.prompt} for q in questions
            ]
            if questions
            else [{"id": f"ask_{i}", "prompt": a} for i, a in enumerate(self.proposal.asks)],
        }

    def run(self) -> dict[str, Any]:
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
