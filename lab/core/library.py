"""Load and validate the YAML experiment library (brands, problems, proposals, mixes)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

LIBRARY_DIR_NAME = "library"
DEFAULT_LIBRARY_ROOT = Path(__file__).resolve().parents[1] / LIBRARY_DIR_NAME

# Slot names brands may leave open for Phase A fact-sheet fill.
KNOWN_SLOT_NAMES = frozenset(
    {
        "channels",
        "sku_mix",
        "sku_count",
        "warehouses",
        "lead_time_days",
        "replenishment_cycle_days",
        "demand_volatility",
        "primary_pain",
    }
)


class LibraryError(Exception):
    """Raised when a library file is missing, unreadable, or fails validation."""


# --- Brand roster (skeleton) ------------------------------------------------


class BrandIdentity(BaseModel):
    """Locked brand identity — not filled during the experiment interview."""

    id: str
    name: str
    fictional: bool = True
    region: str
    country: str
    industry: str
    currency: str
    arr_band_label: str
    arr_local: float = Field(ge=0)

    @field_validator("id")
    @classmethod
    def _id_shape(cls, v: str) -> str:
        if not v or not str(v).strip():
            raise ValueError("brand id cannot be empty")
        return str(v).strip()


class BrandPersona(BaseModel):
    locale_vibe: str
    communication_style: str
    expectations: str
    formality: str
    language_notes: str
    ops_name_style: str
    finance_name_style: str
    constraint: str
    hidden_tradeoff: str
    customer_maturity: str


class CandidateSlot(BaseModel):
    """Open slot with a candidate list (optionally min/max picks)."""

    candidates: list[str] = Field(min_length=1)
    min: int | None = Field(default=None, ge=0)
    max: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _bounds(self) -> CandidateSlot:
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"min ({self.min}) cannot be greater than max ({self.max})")
        if self.min is not None and self.min > len(self.candidates):
            raise ValueError(
                f"min ({self.min}) cannot exceed the number of candidates "
                f"({len(self.candidates)})"
            )
        return self


class NumericSlot(BaseModel):
    """Open numeric slot with an allowed range; hint is today's seed only."""

    min: float
    max: float
    hint: float | None = None

    @model_validator(mode="after")
    def _bounds(self) -> NumericSlot:
        if self.min > self.max:
            raise ValueError(f"min ({self.min}) cannot be greater than max ({self.max})")
        if self.hint is not None and not (self.min <= self.hint <= self.max):
            raise ValueError(
                f"hint ({self.hint}) must sit inside the allowed range "
                f"[{self.min}, {self.max}]"
            )
        return self


class BrandSlots(BaseModel):
    channels: CandidateSlot
    sku_mix: CandidateSlot
    sku_count: NumericSlot
    warehouses: NumericSlot
    lead_time_days: NumericSlot
    replenishment_cycle_days: NumericSlot
    demand_volatility: NumericSlot
    primary_pain: CandidateSlot


class BrandEntry(BaseModel):
    identity: BrandIdentity
    persona: BrandPersona
    slots: BrandSlots

    @property
    def id(self) -> str:
        return self.identity.id

    @property
    def name(self) -> str:
        return self.identity.name


class Roster(BaseModel):
    version: int = 2
    brands: list[BrandEntry] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> Roster:
        seen: set[str] = set()
        dupes: list[str] = []
        for b in self.brands:
            if b.id in seen:
                dupes.append(b.id)
            seen.add(b.id)
        if dupes:
            raise ValueError(
                "duplicate brand id(s) in roster: " + ", ".join(sorted(set(dupes)))
            )
        return self


# --- Fact sheets (filled slot values from Phase A) --------------------------


class FactSheet(BaseModel):
    """Concrete slot values for one brand after interview / dry-run fill."""

    brand_id: str
    slots: dict[str, Any] = Field(default_factory=dict)
    evidence: dict[str, str] = Field(
        default_factory=dict,
        description="Short brand quote supporting each filled slot",
    )
    locked_slots: list[str] = Field(
        default_factory=list,
        description="Slots that already have a value and must not change in later runs",
    )
    source_turn_ids: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Per-slot list of turn ids that contributed evidence (appended across runs)",
    )
    filled_at: datetime | str | None = None
    locked: bool = False

    @field_validator("brand_id")
    @classmethod
    def _brand_id(cls, v: str) -> str:
        if not v or not str(v).strip():
            raise ValueError("brand_id cannot be empty")
        return str(v).strip()

    @field_validator("source_turn_ids", mode="before")
    @classmethod
    def _coerce_source_turn_ids(cls, v: Any) -> dict[str, list[str]]:
        # Legacy sheets stored a flat list of turn ids — drop to {} (can't attribute).
        if v is None:
            return {}
        if isinstance(v, list):
            return {}
        if isinstance(v, dict):
            out: dict[str, list[str]] = {}
            for k, ids in v.items():
                if isinstance(ids, list):
                    out[str(k)] = [str(x) for x in ids]
                elif ids is None:
                    out[str(k)] = []
                else:
                    out[str(k)] = [str(ids)]
            return out
        return {}

    @model_validator(mode="after")
    def _known_slots(self) -> FactSheet:
        unknown = sorted(set(self.slots) - KNOWN_SLOT_NAMES)
        if unknown:
            raise ValueError(
                "unknown slot name(s): "
                + ", ".join(unknown)
                + ". Allowed slots: "
                + ", ".join(sorted(KNOWN_SLOT_NAMES))
            )
        bad_ev = sorted(set(self.evidence) - KNOWN_SLOT_NAMES)
        if bad_ev:
            raise ValueError(
                "evidence has unknown slot name(s): " + ", ".join(bad_ev)
            )
        bad_turns = sorted(set(self.source_turn_ids) - KNOWN_SLOT_NAMES)
        if bad_turns:
            raise ValueError(
                "source_turn_ids has unknown slot name(s): " + ", ".join(bad_turns)
            )
        return self


# --- Problems ---------------------------------------------------------------


class ProblemSpec(BaseModel):
    id: str
    title: str
    summary: str = ""
    one_liner: str = ""
    interview_focus: str = ""
    known_features: list[str] = Field(min_length=1)
    family_to_feature: dict[str, str] = Field(default_factory=dict)
    family_modules: dict[str, list[str]] = Field(default_factory=dict)
    feature_to_modules: dict[str, list[str]] = Field(default_factory=dict)
    default_modules: list[str] = Field(default_factory=list)
    slots_needed: list[str] = Field(min_length=1)
    pack: str | None = Field(
        default=None,
        description="Problem pack id (e.g. fill_rate), or null for talk-only runs",
    )

    @field_validator("pack", mode="before")
    @classmethod
    def _pack_null(cls, v: Any) -> str | None:
        if v is None:
            return None
        text = str(v).strip()
        if not text or text.lower() in ("null", "none", "~"):
            return None
        return text

    @model_validator(mode="after")
    def _cross_refs(self) -> ProblemSpec:
        known = set(self.known_features)
        for family, feature in self.family_to_feature.items():
            if feature not in known:
                raise ValueError(
                    f"family_to_feature[{family!r}] points to {feature!r}, "
                    f"which is not in known_features"
                )
        for feature in self.feature_to_modules:
            if feature not in known:
                raise ValueError(
                    f"feature_to_modules has key {feature!r}, "
                    f"which is not in known_features"
                )
        bad = [s for s in self.slots_needed if s not in KNOWN_SLOT_NAMES]
        if bad:
            raise ValueError(
                "slots_needed has unknown slot name(s): "
                + ", ".join(bad)
                + ". Allowed: "
                + ", ".join(sorted(KNOWN_SLOT_NAMES))
            )
        return self


# --- Proposals --------------------------------------------------------------


class ProposalCapability(BaseModel):
    id: str
    name: str
    summary: str = ""


class ChangePolicy(BaseModel):
    """What the proposal may change between Phase C rounds."""

    allowed: list[str] = Field(min_length=1)
    max_per_round: int = Field(ge=1)


class CloseQuestion(BaseModel):
    id: str
    prompt: str


class ProposalSpec(BaseModel):
    id: str
    title: str
    version: str = "v1"
    problem_id: str | None = None
    summary: str = ""
    pitch: str = ""
    asks: list[str] = Field(default_factory=list)
    close_questions: list[CloseQuestion] = Field(default_factory=list)
    diagnosis_surfaces: list[str] = Field(default_factory=list)
    metric_clarification: str = ""
    capabilities: list[ProposalCapability] = Field(min_length=1)
    explicitly_not_built: list[str] = Field(default_factory=list)
    not_included: list[str] = Field(default_factory=list)
    iteration_policy: str = ""
    change_policy: ChangePolicy
    default_ui_config: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _merge_not_included(self) -> ProposalSpec:
        # Accept either field name; expose the union on both.
        merged = list(dict.fromkeys([*self.explicitly_not_built, *self.not_included]))
        self.explicitly_not_built = merged
        self.not_included = merged
        if not self.pitch and self.summary:
            self.pitch = self.summary
        return self


# --- Mixes (optional experiment recipes) ------------------------------------


class MixSpec(BaseModel):
    id: str
    title: str = ""
    problem_id: str
    proposal_id: str
    brand_ids: list[str] = Field(default_factory=list)
    notes: str = ""


# --- Loaded library ---------------------------------------------------------


class Library(BaseModel):
    root: Path
    roster: Roster
    problems: dict[str, ProblemSpec]
    proposals: dict[str, ProposalSpec]
    mixes: dict[str, MixSpec] = Field(default_factory=dict)
    fact_sheets: dict[str, FactSheet] = Field(default_factory=dict)

    model_config = {"arbitrary_types_allowed": True}

    @model_validator(mode="after")
    def _link_checks(self) -> Library:
        brand_ids = {b.id for b in self.roster.brands}
        for mix in self.mixes.values():
            if mix.problem_id not in self.problems:
                raise ValueError(
                    f"mix {mix.id!r} references unknown problem_id {mix.problem_id!r}"
                )
            if mix.proposal_id not in self.proposals:
                raise ValueError(
                    f"mix {mix.id!r} references unknown proposal_id {mix.proposal_id!r}"
                )
            missing = [bid for bid in mix.brand_ids if bid not in brand_ids]
            if missing:
                raise ValueError(
                    f"mix {mix.id!r} references unknown brand id(s): "
                    + ", ".join(missing)
                )
        for prop in self.proposals.values():
            if prop.problem_id and prop.problem_id not in self.problems:
                raise ValueError(
                    f"proposal {prop.id!r} references unknown problem_id "
                    f"{prop.problem_id!r}"
                )
        for sheet in self.fact_sheets.values():
            if sheet.brand_id not in brand_ids:
                raise ValueError(
                    f"fact sheet for {sheet.brand_id!r} has no matching brand "
                    "in the roster"
                )
        return self


def _plain_english_validation(exc: ValidationError, *, where: str) -> str:
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(x) for x in err.get("loc", ()) if x != "__root__")
        msg = err.get("msg", "invalid value")
        if msg.startswith("Value error, "):
            msg = msg[len("Value error, ") :]
        if loc:
            parts.append(f"{loc}: {msg}")
        else:
            parts.append(msg)
    detail = "; ".join(parts) if parts else str(exc)
    return f"Invalid library file {where}: {detail}"


def _read_yaml(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise LibraryError(f"Could not read {path}: {e}") from e
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise LibraryError(f"Could not parse YAML in {path}: {e}") from e
    if data is None:
        raise LibraryError(f"{path} is empty — expected a YAML mapping")
    if not isinstance(data, dict):
        raise LibraryError(
            f"{path} must start with a YAML mapping (got {type(data).__name__})"
        )
    return data


def _validate(model_cls: type[BaseModel], data: Any, *, where: str) -> BaseModel:
    try:
        return model_cls.model_validate(data)
    except ValidationError as e:
        raise LibraryError(_plain_english_validation(e, where=where)) from e


def _stem_id(data: dict, path: Path) -> str:
    file_id = data.get("id") or path.stem
    if not isinstance(file_id, str) or not file_id.strip():
        raise LibraryError(f"{path} is missing a non-empty 'id' field")
    return file_id.strip()


def load_library(root: Path | None = None) -> Library:
    """Load roster + problems/proposals/mixes/fact sheets under ``lab/library/``.

    Raises ``LibraryError`` with plain-English messages on any failure.
    """
    lib_root = Path(root) if root is not None else DEFAULT_LIBRARY_ROOT
    if not lib_root.is_dir():
        raise LibraryError(f"Library folder not found: {lib_root}")

    roster_path = lib_root / "brands" / "roster.yaml"
    if not roster_path.is_file():
        raise LibraryError(
            f"Brand roster missing — expected {roster_path}. "
            "Each brand needs identity (locked), persona, and open slots."
        )
    roster = _validate(Roster, _read_yaml(roster_path), where=str(roster_path))
    assert isinstance(roster, Roster)

    problems: dict[str, ProblemSpec] = {}
    problems_dir = lib_root / "problems"
    if problems_dir.is_dir():
        for path in sorted(problems_dir.glob("*.yaml")):
            raw = _read_yaml(path)
            pid = _stem_id(raw, path)
            if "id" not in raw:
                raw = {**raw, "id": pid}
            spec = _validate(ProblemSpec, raw, where=str(path))
            assert isinstance(spec, ProblemSpec)
            if spec.id in problems:
                raise LibraryError(
                    f"Duplicate problem id {spec.id!r} "
                    f"(seen again in {path.name})"
                )
            problems[spec.id] = spec
    if not problems:
        raise LibraryError(
            f"No problem specs found under {problems_dir} "
            "(expected at least one *.yaml)"
        )

    proposals: dict[str, ProposalSpec] = {}
    proposals_dir = lib_root / "proposals"
    if proposals_dir.is_dir():
        for path in sorted(proposals_dir.glob("*.yaml")):
            raw = _read_yaml(path)
            pid = _stem_id(raw, path)
            if "id" not in raw:
                raw = {**raw, "id": pid}
            spec = _validate(ProposalSpec, raw, where=str(path))
            assert isinstance(spec, ProposalSpec)
            if spec.id in proposals:
                raise LibraryError(
                    f"Duplicate proposal id {spec.id!r} "
                    f"(seen again in {path.name})"
                )
            proposals[spec.id] = spec
    if not proposals:
        raise LibraryError(
            f"No proposal specs found under {proposals_dir} "
            "(expected at least one *.yaml)"
        )

    mixes: dict[str, MixSpec] = {}
    mixes_dir = lib_root / "mixes"
    if mixes_dir.is_dir():
        for path in sorted(mixes_dir.glob("*.yaml")):
            raw = _read_yaml(path)
            mid = _stem_id(raw, path)
            if "id" not in raw:
                raw = {**raw, "id": mid}
            spec = _validate(MixSpec, raw, where=str(path))
            assert isinstance(spec, MixSpec)
            if spec.id in mixes:
                raise LibraryError(
                    f"Duplicate mix id {spec.id!r} (seen again in {path.name})"
                )
            mixes[spec.id] = spec

    fact_sheets: dict[str, FactSheet] = {}
    sheets_dir = lib_root / "brands" / "fact_sheets"
    if sheets_dir.is_dir():
        for path in sorted(sheets_dir.glob("*.yaml")):
            raw = _read_yaml(path)
            if "brand_id" not in raw:
                raw = {**raw, "brand_id": path.stem}
            spec = _validate(FactSheet, raw, where=str(path))
            assert isinstance(spec, FactSheet)
            if spec.brand_id in fact_sheets:
                raise LibraryError(
                    f"Duplicate fact sheet for brand {spec.brand_id!r} "
                    f"(seen again in {path.name})"
                )
            fact_sheets[spec.brand_id] = spec

    try:
        return Library(
            root=lib_root,
            roster=roster,
            problems=problems,
            proposals=proposals,
            mixes=mixes,
            fact_sheets=fact_sheets,
        )
    except ValidationError as e:
        raise LibraryError(_plain_english_validation(e, where=str(lib_root))) from e
