"""Load and aggregate experiment run artifacts for teammate views."""
from __future__ import annotations

import json
import statistics
import sys
from collections import Counter
from pathlib import Path

LAB = Path(__file__).resolve().parents[1]
if str(LAB) not in sys.path:
    sys.path.insert(0, str(LAB))

from labels import normalize_phrase, run_label  # noqa: E402
from run_experiment import load_brands  # noqa: E402

RUNS = LAB / "runs"


def list_run_dirs() -> list[Path]:
    if not RUNS.exists():
        return []
    return sorted(
        [p.parent for p in RUNS.glob("*/experiment.json")],
        key=lambda p: p.name,
        reverse=True,
    )


def load_json(path: Path, default=None):
    if default is None:
        default = {}
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default


def load_run(run_dir: Path) -> dict:
    run_dir = Path(run_dir)
    cfg = load_json(run_dir / "experiment.json", {})
    sats = load_json(run_dir / "satisfaction_results.json", [])
    usage = load_json(run_dir / "usage.json", {})
    journeys = {}
    jdir = run_dir / "ui_journeys"
    if jdir.exists():
        for f in jdir.glob("*_ui_journey.json"):
            data = load_json(f, {})
            bid = data.get("brand_id") or f.stem.split("_")[0]
            journeys[bid] = data
    # Enrich satisfaction rows with journey if nested missing
    for s in sats:
        bid = s.get("brand_id")
        if bid and "ui_journey" not in s and bid in journeys:
            s["ui_journey"] = journeys[bid]
    brands_by_id = {b["id"]: b for b in load_brands()}
    return {
        "dir": run_dir,
        "config": cfg,
        "satisfactions": sats,
        "usage": usage,
        "journeys": journeys,
        "brands_by_id": brands_by_id,
        "label": run_label(run_dir),
    }


def completed_runs(*, require_feedback: bool = False) -> list[Path]:
    """Runs with completed state and/or satisfaction file.

    Teammate dropdowns should use require_feedback=True so empty/interrupted
    attempts are hidden and labels stay meaningful.
    """
    out = []
    for d in list_run_dirs():
        cfg = load_json(d / "experiment.json", {})
        sats_path = d / "satisfaction_results.json"
        sats = load_json(sats_path, []) if sats_path.exists() else []
        has_feedback = isinstance(sats, list) and len(sats) > 0
        if require_feedback:
            if has_feedback:
                out.append(d)
            continue
        if cfg.get("state") == "completed" or has_feedback or sats_path.exists():
            out.append(d)
    return out


def verdict_runs() -> list[Path]:
    """Runs that can show a real Verdict / Brand feedback page."""
    return completed_runs(require_feedback=True)


def pick_default_run() -> Path | None:
    runs = verdict_runs() or completed_runs()
    return runs[0] if runs else None


def would_pilot_count(sats: list[dict], pass_score: int = 4) -> tuple[int, int]:
    total = len(sats)
    passed = sum(1 for s in sats if s.get("final_satisfied") or (s.get("final_score") or 0) >= pass_score)
    # Prefer final_satisfied when present
    if any("final_satisfied" in s for s in sats):
        passed = sum(1 for s in sats if s.get("final_satisfied"))
    return passed, total


def final_history(s: dict) -> dict:
    hist = s.get("history") or []
    return hist[-1] if hist else {}


def top_phrases(items: list[str], n: int = 5) -> list[dict]:
    counter: Counter[str] = Counter()
    examples: dict[str, str] = {}
    for raw in items:
        key = normalize_phrase(raw)
        if not key or len(key) < 8:
            continue
        counter[key] += 1
        examples.setdefault(key, raw.strip())
    out = []
    for key, count in counter.most_common(n):
        out.append({"key": key, "count": count, "example": examples[key]})
    return out


def aggregate_must_haves(sats: list[dict], n: int = 5) -> list[dict]:
    items = []
    for s in sats:
        h = final_history(s)
        items.extend(h.get("must_have_next") or [])
    return top_phrases(items, n=n)


def aggregate_gaps_for_no(sats: list[dict], n: int = 3) -> list[dict]:
    items = []
    for s in sats:
        if s.get("final_satisfied"):
            continue
        h = final_history(s)
        items.extend(h.get("gaps") or [])
    return top_phrases(items, n=n)


def score_distribution(sats: list[dict]) -> dict[int, int]:
    dist = {i: 0 for i in range(1, 6)}
    for s in sats:
        sc = int(s.get("final_score") or 0)
        if 1 <= sc <= 5:
            dist[sc] += 1
    return dist


def breakdown_table(sats: list[dict], brands_by_id: dict) -> list[dict]:
    groups: dict[tuple, dict] = {}
    for s in sats:
        bid = s.get("brand_id")
        b = brands_by_id.get(bid, {})
        country = s.get("country") or b.get("country") or "Unknown"
        family = b.get("seeded_problem_family") or "Unknown"
        key = (country, family)
        g = groups.setdefault(
            key,
            {"Country": country, "Problem family": family, "Brands": 0, "Would pilot": 0, "Score sum": 0.0},
        )
        g["Brands"] += 1
        if s.get("final_satisfied"):
            g["Would pilot"] += 1
        g["Score sum"] += float(s.get("final_score") or 0)
    rows = []
    for g in groups.values():
        n = g["Brands"] or 1
        rows.append(
            {
                "Country": g["Country"],
                "Problem family": g["Problem family"],
                "Brands": g["Brands"],
                "Would pilot": g["Would pilot"],
                "Avg score": round(g["Score sum"] / n, 2),
            }
        )
    rows.sort(key=lambda r: (-r["Would pilot"], -r["Avg score"]))
    return rows


def estimate_cost_per_brand(kind: str = "phase_c") -> float | None:
    """Median $/brand from prior live runs of similar kind."""
    rates = []
    for d in list_run_dirs():
        cfg = load_json(d / "experiment.json", {})
        if cfg.get("mode") != "live":
            continue
        usage = load_json(d / "usage.json", {})
        spend = usage.get("estimated_cost_usd", usage.get("usd"))
        n = len(cfg.get("brand_ids") or [])
        if not n:
            sats = load_json(d / "satisfaction_results.json", [])
            n = len(sats)
        if spend and n:
            # Prefer phase-C-like folders for phase_c estimates
            name = d.name.lower()
            if kind == "phase_c" and "phasec" not in name and "phase_c" not in name:
                if "lean" not in name:
                    continue
            rates.append(float(spend) / n)
    if not rates:
        return None
    return float(statistics.median(rates))


def estimate_cost(brands: int, kind: str = "phase_c") -> str:
    rate = estimate_cost_per_brand(kind)
    if rate is None:
        return "estimate unavailable"
    return f"about ${rate * brands:.2f}"
