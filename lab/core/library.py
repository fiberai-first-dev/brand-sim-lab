"""Load and validate the YAML experiment library (brands, problems, proposals, mixes)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

LIBRARY_DIR_NAME = "library"
DEFAULT_LIBRARY_ROOT = Path(__file__).resolve().parents[1] / LIBRARY_DIR_NAME


class LibraryError(Exception):
    """Raised when a library file is missing, unreadable, or fails validation."""


# --- Brand roster -----------------------------------------------------------


class LockedFacts(BaseModel):
    fictional: bool = True
    region: str
    country: str
    industry: str
    channels: list[str] = Field(min_length=1)
    primary_pain: str
    constraint: str
    operations_lead: str
    finance_lead: str
    lead_time_days: int = Field(ge=1)
    replenishment_cycle_days: int = Field(ge=1)
    demand_volatility: float = Field(ge=0)
    hidden_tradeoff: str
    customer_maturity: str
    seeded_problem_family: str
    currency: str
    arr_band_label: str
    arr_local: float = Field(ge=0)
    sku_count_seed: int = Field(ge=1)
    warehouse_count_seed: int = Field(ge=1)


class BrandPersona(BaseModel):
    locale_vibe: str
    communication_style: str
    expectations: str
    formality: str
    language_notes: str
    ops_name_style: str
    finance_name_style: str


class BrandEntry(BaseModel):
    id: str
    name: str
    locked_facts: LockedFacts
    persona: BrandPersona

    @field_validator("id")
    @classmethod
    def _id_shape(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("brand id cannot be empty")
        return v.strip()


class Roster(BaseModel):
    version: int = 1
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


# --- Problems ---------------------------------------------------------------


class ProblemSpec(BaseModel):
    id: str
    title: str
    summary: str = ""
    known_features: list[str] = Field(min_length=1)
    family_to_feature: dict[str, str] = Field(default_factory=dict)
    family_modules: dict[str, list[str]] = Field(default_factory=dict)
    feature_to_modules: dict[str, list[str]] = Field(default_factory=dict)
    default_modules: list[str] = Field(default_factory=list)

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
        return self


# --- Proposals --------------------------------------------------------------


class ProposalCapability(BaseModel):
    id: str
    name: str
    summary: str = ""


class ProposalSpec(BaseModel):
    id: str
    title: str
    version: str = "v1"
    problem_id: str | None = None
    summary: str = ""
    diagnosis_surfaces: list[str] = Field(default_factory=list)
    metric_clarification: str = ""
    capabilities: list[ProposalCapability] = Field(min_length=1)
    explicitly_not_built: list[str] = Field(default_factory=list)
    iteration_policy: str = ""
    demo_brief_sections: list[str] = Field(default_factory=list)
    default_ui_config: dict[str, Any] = Field(default_factory=dict)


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
        return self


def _plain_english_validation(exc: ValidationError, *, where: str) -> str:
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(x) for x in err.get("loc", ()) if x != "__root__")
        msg = err.get("msg", "invalid value")
        # Strip pydantic's "Value error, " prefix for cleaner English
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
    """Load roster + all problems/proposals/mixes under ``lab/library/``.

    Raises ``LibraryError`` with plain-English messages on any failure.
    """
    lib_root = Path(root) if root is not None else DEFAULT_LIBRARY_ROOT
    if not lib_root.is_dir():
        raise LibraryError(f"Library folder not found: {lib_root}")

    roster_path = lib_root / "brands" / "roster.yaml"
    if not roster_path.is_file():
        raise LibraryError(
            f"Brand roster missing — expected {roster_path}. "
            "Create brands/roster.yaml with locked_facts and persona per brand."
        )
    roster = _validate(Roster, _read_yaml(roster_path), where=str(roster_path))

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

    try:
        return Library(
            root=lib_root,
            roster=roster,
            problems=problems,
            proposals=proposals,
            mixes=mixes,
        )
    except ValidationError as e:
        raise LibraryError(_plain_english_validation(e, where=str(lib_root))) from e
