"""M3 — Explainable per-brand priority scoring."""
from __future__ import annotations

SCORING_VERSION = "v1_lean_poc"
WEIGHTS = {
    "severity": 0.30,
    "urgency": 0.25,
    "expected_benefit": 0.20,
    "evidence_quality": 0.15,
    "feasibility": 0.10,
}


def _clip(x: float) -> float:
    return max(0.0, min(100.0, float(x)))


def score_components(
    *,
    gap_units: float,
    ordered: float,
    confidence: str | float | None,
    missing_fields: list[str],
    has_prereqs: bool,
) -> dict:
    fill_gap_pct = (gap_units / ordered * 100.0) if ordered else 0.0
    severity = _clip(min(100.0, fill_gap_pct * 2.5 + min(gap_units, 80)))
    urgency = _clip(40 + min(gap_units, 40) + (10 if fill_gap_pct > 8 else 0))
    expected_benefit = _clip(min(100.0, gap_units * 1.2))
    conf = str(confidence or "low").lower()
    evidence = {"high": 85.0, "medium": 65.0, "low": 40.0, "unknown": 30.0}.get(conf, 45.0)
    evidence = _clip(evidence - 12 * len(missing_fields))
    feasibility = 75.0 if has_prereqs else 45.0
    if missing_fields:
        feasibility = _clip(feasibility - 8 * len(missing_fields))
    return {
        "severity": severity,
        "urgency": urgency,
        "expected_benefit": expected_benefit,
        "evidence_quality": evidence,
        "feasibility": feasibility,
    }


def priority_score(components: dict) -> dict:
    total = sum(WEIGHTS[k] * components[k] for k in WEIGHTS)
    score = int(round(_clip(total)))
    if score >= 75:
        band = "high"
    elif score >= 50:
        band = "medium"
    else:
        band = "low"
    rationale = sorted(components.keys(), key=lambda k: -components[k])[:3]
    return {
        "score": score,
        "band": band,
        "rationale": rationale,
        "components": components,
        "scoring_version": SCORING_VERSION,
        "weights": WEIGHTS,
    }
