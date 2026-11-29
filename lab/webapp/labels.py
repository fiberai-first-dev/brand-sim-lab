"""Friendly labels and glossary for teammate-facing UI."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

GLOSSARY = {
    "Phase A": ("Brand interview", "Each brand describes how its operations work."),
    "Phase B": ("Needs discovery", "Brands and FyBud agree what the product must do."),
    "Phase C": ("Demo & feedback", "Brands see the product and say whether they'd pilot it."),
    "Lean Action Engine": (
        "Action recommendations",
        "Cards that tell ops what to check first, and why.",
    ),
    "Satisfaction iters": (
        "Feedback rounds",
        "How many times we show it, collect feedback, and tweak the screens.",
    ),
    "Pass score": (
        "Pilot bar",
        "Minimum score (1–5) for a brand to count as 'would pilot'.",
    ),
    "UI-only loop": (
        "Screen fixes between rounds",
        "Layout and wording only. No new features.",
    ),
    "Capability request": (
        "Feature request",
        "Ask for something new to be built, then re-tested.",
    ),
    "OTIF": ("On-time in-full", "Share of orders delivered on time and complete."),
    "Fill rate": ("Fill rate", "Share of ordered units actually delivered."),
    "needs_review": ("Needs review", "Item flagged for an owner to check."),
    "dry-run": ("Practice (no cost)", "Uses stored / scripted answers — no OpenAI spend."),
    "live": ("Real AI agents", "Calls OpenAI; brands and FyBud respond live."),
}

# Underlying status strings stay the same; UI shows these labels.
STATUS_LABELS = {
    "open": "Waiting for build",
    "new": "Waiting for build",
    "picked": "Being built",
    "building": "Being built",
    "in_progress": "Being built",
    "ready_to_eval": "Ready to test",
    "done": "Tested",
    "wont_do": "Won't do",
}

JOB_STATE_LABELS = {
    "running": "Running",
    "succeeded": "Done",
    "failed": "Failed",
    "finished": "Done",
}

SOLUTION_FRIENDLY = {
    "lean": "Action cards",
    "lean_action": "Action cards",
    "otif": "OTIF dashboard",
    "fill": "Fill-rate kit",
}


def glossary_label(term: str) -> str:
    entry = GLOSSARY.get(term)
    return entry[0] if entry else term


def glossary_help(term: str) -> str:
    entry = GLOSSARY.get(term)
    return entry[1] if entry else ""


def mode_label(mode: str) -> str:
    m = (mode or "").lower()
    if m == "dry-run":
        return glossary_label("dry-run")
    if m == "live":
        return glossary_label("live")
    return mode or "Unknown"


def status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status or "Unknown")


def job_state_label(state: str) -> str:
    return JOB_STATE_LABELS.get(state, state or "Unknown")


def fmt(value, empty: str = "Not run in this experiment"):
    if value is None:
        return empty
    if isinstance(value, float) and value != value:  # NaN
        return empty
    if isinstance(value, str) and value.strip() in ("", "—", "-", "None", "null", "nan"):
        return empty
    return value


def _parse_run_stamp(name: str) -> datetime | None:
    m = re.match(r"^(\d{8})_(\d{6})", name)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    except ValueError:
        return None


def _solution_from_config(cfg: dict, folder_name: str) -> str:
    ext = (cfg.get("solution_extension") or "").lower()
    if "lean" in ext or "action" in ext:
        return "Action cards"
    if "lean" in folder_name.lower():
        return "Action cards"
    if cfg.get("phases") and any("lean" in str(p).lower() for p in cfg["phases"]):
        return "Action cards"
    if "phaseC" in folder_name or "phase_c" in folder_name.lower():
        return "Demo & feedback"
    return "Fill-rate kit"


def run_label(run_dir: Path, *, host: bool = False, include_time: bool = True) -> str:
    """Friendly run label: '14 Nov 12:55 · 30 brands · live · Action cards'."""
    run_dir = Path(run_dir)
    cfg: dict = {}
    exp = run_dir / "experiment.json"
    if exp.exists():
        try:
            cfg = json.loads(exp.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            cfg = {}

    dt = _parse_run_stamp(run_dir.name)
    if dt and include_time:
        date_bit = dt.strftime("%d %b %H:%M")
    elif dt:
        date_bit = dt.strftime("%d %b")
    else:
        date_bit = run_dir.name[:8]

    sats_path = run_dir / "satisfaction_results.json"
    n_sat = 0
    if sats_path.exists():
        try:
            n_sat = len(json.loads(sats_path.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            n_sat = 0

    n = n_sat or len(cfg.get("brand_ids") or [])
    brands_bit = f"{n} brands" if n else "brands unknown"

    mode_bit = mode_label(cfg.get("mode", "live" if "live" in run_dir.name else "dry-run"))
    if "practice" in mode_bit.lower():
        mode_short = "practice"
    elif "real" in mode_bit.lower() or (cfg.get("mode") == "live"):
        mode_short = "live"
    else:
        mode_short = cfg.get("mode") or "run"

    solution = _solution_from_config(cfg, run_dir.name)
    label = f"{date_bit} · {brands_bit} · {mode_short} · {solution}"
    state = (cfg.get("state") or "").lower()
    if state and state not in ("completed", "finished", "succeeded") and n_sat == 0:
        label += f" · {state}"
    if host:
        return f"{label}  ({run_dir.name})"
    return label


def unique_run_labels(run_dirs: list[Path], *, host: bool = False) -> dict[str, Path]:
    """Map unique display label → run dir (safe for Streamlit selectbox)."""
    out: dict[str, Path] = {}
    seen: dict[str, int] = {}
    for p in run_dirs:
        base = run_label(p, host=False, include_time=True)
        count = seen.get(base, 0) + 1
        seen[base] = count
        label = base if count == 1 else f"{base} · #{count}"
        if host:
            label = f"{label}  ({p.name})"
        # Absolute last-resort uniqueness
        while label in out:
            count += 1
            label = f"{base} · #{count}"
        out[label] = Path(p)
    return out


def run_label_caption(run_dir: Path) -> str:
    return Path(run_dir).name


def first_sentences(text: str, n: int = 3) -> str:
    if not text:
        return ""
    # Strip markdown headings
    lines = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("#"):
            continue
        lines.append(s)
    cleaned = " ".join(lines)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    return " ".join(parts[:n]).strip()


def normalize_phrase(text: str) -> str:
    t = (text or "").strip().lower()
    t = re.sub(r"[^a-z0-9\s\-_/]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    # Truncate long phrases for clustering key
    if len(t) > 80:
        t = t[:80].rsplit(" ", 1)[0]
    return t
