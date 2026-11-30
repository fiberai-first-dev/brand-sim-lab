"""Plain on-screen names for the Ops Idea Lab (see docs/LAB_UX_REDESIGN.md)."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

# Glossary: internal term / stage / field → (plain label, one-line help)
GLOSSARY: dict[str, tuple[str, str]] = {
    "problem": (
        "The problem",
        "A saved description of the ops pain: who feels it, how it shows up, and how brands measure it.",
    ),
    "problem_card": (
        "The problem",
        "A saved description of the ops pain: who feels it, how it shows up, and how brands measure it.",
    ),
    "talk_only": (
        "Talk only, no demo",
        "Conversation with no synthetic data and no dashboard demo.",
    ),
    "proposal": (
        "Your idea",
        "The pitch, what's in and out, and the questions you want brands to answer.",
    ),
    "mix": (
        "Brand panel",
        "Which fictional brands take part in this test.",
    ),
    "brand_roster": (
        "Brand panel",
        "Which fictional brands take part in this test.",
    ),
    "fact_sheet": (
        "What we know about this brand",
        "What the brand has told us about itself — channels, SKUs, warehouses — saved and reused.",
    ),
    "context": (
        "Getting to know the brand",
        "Brand describes its business.",
    ),
    "pitch": (
        "Your pitch",
        "FyBud presents your idea.",
    ),
    "qa": (
        "Questions and objections",
        "Brand pushes back and asks questions.",
    ),
    "demo": (
        "Demo on their data",
        "Brand sees its own dashboard.",
    ),
    "change_round": (
        "Requested tweaks",
        "Brand asks for tweaks; FyBud describes them as done.",
    ),
    "close": (
        "Final verdict",
        "Final questions: pilot, price, data, objection.",
    ),
    "pilot_score": (
        "Would pilot (1–5)",
        "Brand's 1–5 answer to whether they would pilot this.",
    ),
    "change_round_score": (
        "Reaction to tweaks",
        "How the brand reacted to described tweaks (not built ones) — this runs high.",
    ),
    "dry-run": (
        "Practice run (free)",
        "Scripted replies, no AI, free.",
    ),
    "live": (
        "Real",
        "AI brands; spends against the test budget.",
    ),
    "commit_time_and_data": (
        "Will give time and data",
        "Whether the brand will give ops time next week and share the data a pilot needs.",
    ),
    "price_reaction": (
        "Price they'd accept",
        "What monthly price would feel fair.",
    ),
    "top_objection": (
        "Top objection",
        "The strongest reason not to pilot.",
    ),
    "data_wont_share": (
        "Data they won't share",
        "What the brand refuses to share with a vendor.",
    ),
}

STAGE_LABELS = {
    "context": "Getting to know the brand",
    "pitch": "Your pitch",
    "qa": "Questions and objections",
    "demo": "Demo on their data",
    "change_round": "Requested tweaks",
    "close": "Final verdict",
}

FIELD_LABELS = {
    "pilot_score": "Would pilot (1–5)",
    "commit_time_and_data": "Will give time and data",
    "price_reaction": "Price they'd accept",
    "price_amount": "Price amount",
    "data_wont_share": "Data they won't share",
    "top_objection": "Top objection",
    "change_round_score": "Reaction to tweaks",
    "raw_text": "Full answer",
}

STATUS_LABELS = {
    "open": "Waiting for review",
    "new": "Waiting for review",
    "approve": "Approved",
    "reject": "Rejected",
    "later": "Saved for later",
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

COMMIT_LABELS = {
    "yes": "Yes",
    "no": "No",
    "maybe": "Maybe",
    "conditional": "Maybe",
}

SLOT_LABELS = {
    "channels": "Channels",
    "sku_mix": "Product mix",
    "sku_count": "Number of SKUs",
    "warehouses": "Warehouses",
    "lead_time_days": "Lead time (days)",
    "replenishment_cycle_days": "Replenishment cycle (days)",
    "demand_volatility": "Demand volatility",
    "primary_pain": "Primary pain",
}


def glossary_label(term: str) -> str:
    entry = GLOSSARY.get(term) or GLOSSARY.get((term or "").lower())
    return entry[0] if entry else term


def glossary_help(term: str) -> str:
    entry = GLOSSARY.get(term) or GLOSSARY.get((term or "").lower())
    return entry[1] if entry else ""


def stage_label(stage: str) -> str:
    key = (stage or "").strip().lower()
    if key in STAGE_LABELS:
        return STAGE_LABELS[key]
    return (stage or "").replace("_", " ").strip().title() or "—"


def field_label(field: str) -> str:
    key = (field or "").strip()
    if key in FIELD_LABELS:
        return FIELD_LABELS[key]
    return key.replace("_", " ").strip().title() or "—"


def slot_label(slot: str) -> str:
    return SLOT_LABELS.get(slot, (slot or "").replace("_", " ").title())


def mode_label(mode: str) -> str:
    m = (mode or "").lower()
    if m == "dry-run":
        return glossary_label("dry-run")
    if m == "live":
        return glossary_label("live")
    return mode or "Unknown"


def status_label(status: str) -> str:
    return STATUS_LABELS.get(status, (status or "Unknown").replace("_", " ").title())


def job_state_label(state: str) -> str:
    return JOB_STATE_LABELS.get(state, state or "Unknown")


def commit_label(value: str | None) -> str:
    if value is None:
        return "—"
    key = str(value).strip().lower()
    return COMMIT_LABELS.get(key, str(value))


def fmt(value, empty: str = "—"):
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


def friendly_date(value: str | datetime | None) -> str:
    if value is None:
        return "—"
    if isinstance(value, datetime):
        return value.strftime("%-d %b").lstrip("0") if False else value.strftime("%d %b").lstrip("0")
    text = str(value).strip()
    if not text:
        return "—"
    # ISO or run-id stamp
    dt = _parse_run_stamp(text)
    if dt:
        return dt.strftime("%d %b").lstrip("0")
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.strftime("%d %b").lstrip("0")
    except ValueError:
        return text[:10]


def test_display_name(
    *,
    idea_title: str | None,
    brand_count: int,
    created: str | datetime | None,
    fallback: str = "Untitled test",
) -> str:
    title = (idea_title or "").strip() or fallback
    date_bit = friendly_date(created)
    brands_bit = f"{brand_count} brand{'s' if brand_count != 1 else ''}"
    return f"{title} · {brands_bit} · {date_bit}"


def run_label(run_dir: Path, *, host: bool = False, include_time: bool = True) -> str:
    """Friendly run label used by older helpers; prefer test_display_name for new UI."""
    run_dir = Path(run_dir)
    cfg: dict = {}
    exp = run_dir / "experiment.json"
    if exp.exists():
        try:
            cfg = json.loads(exp.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            cfg = {}

    exp_cfg = cfg.get("experiment") or cfg
    proposal = (exp_cfg.get("proposal") or {}) if isinstance(exp_cfg.get("proposal"), dict) else {}
    idea = proposal.get("title") if proposal else None
    if not idea:
        idea = str(exp_cfg.get("proposal") or cfg.get("proposal") or "Test")

    dt = _parse_run_stamp(run_dir.name)
    n = len(cfg.get("brand_ids") or exp_cfg.get("brands", {}).get("ids") or [])
    label = test_display_name(idea_title=str(idea), brand_count=n, created=dt or run_dir.name)
    mode = (exp_cfg.get("run") or {}).get("mode") or cfg.get("mode")
    if mode:
        label += f" · {mode_label(str(mode))}"
    if host:
        return f"{label}  ({run_dir.name})"
    return label


def unique_run_labels(run_dirs: list[Path], *, host: bool = False) -> dict[str, Path]:
    out: dict[str, Path] = {}
    seen: dict[str, int] = {}
    for p in run_dirs:
        base = run_label(p, host=False, include_time=True)
        count = seen.get(base, 0) + 1
        seen[base] = count
        label = base if count == 1 else f"{base} · #{count}"
        if host:
            label = f"{label}  ({p.name})"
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
    if len(t) > 80:
        t = t[:80].rsplit(" ", 1)[0]
    return t
