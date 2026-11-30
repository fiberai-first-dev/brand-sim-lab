"""Read/write experiment.yaml, library templates, and scan run folders for the webapp."""
from __future__ import annotations

import io
import json
import re
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

WEBAPP = Path(__file__).resolve().parent
LAB = WEBAPP.parent
REPO = LAB.parent
EXPERIMENTS = LAB / "experiments"
LIBRARY = LAB / "library"

USD_TO_INR = 83.0

# Re-export plain stage labels for callers that import from here.
try:
    from labels import (  # noqa: E402
        commit_label,
        field_label,
        friendly_date,
        mode_label,
        normalize_phrase,
        stage_label,
        test_display_name,
    )
except ModuleNotFoundError:  # imported as lab.webapp.experiment_io
    from lab.webapp.labels import (  # noqa: E402
        commit_label,
        field_label,
        friendly_date,
        mode_label,
        normalize_phrase,
        stage_label,
        test_display_name,
    )

STAGE_LABELS = {
    "context": "Getting to know the brand",
    "pitch": "Your pitch",
    "qa": "Questions and objections",
    "demo": "Demo on their data",
    "change_round": "Requested tweaks",
    "close": "Final verdict",
}


def ensure_repo_on_path() -> None:
    import sys

    for p in (REPO, LAB, WEBAPP):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))


def load_library_safe():
    ensure_repo_on_path()
    from lab.core.library import load_library

    return load_library(LIBRARY)


def last_experiment_yaml() -> Path | None:
    if not EXPERIMENTS.is_dir():
        return None
    files = sorted(
        EXPERIMENTS.glob("*/experiment.yaml"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return files[0] if files else None


def read_experiment_dict(path: Path | None = None) -> dict[str, Any]:
    path = path or last_experiment_yaml()
    if path is None or not path.is_file():
        return {
            "name": "new_test",
            "brands": {"ids": ["B01", "B02"]},
            "problem": "fill_rate_otif",
            "proposal": "lean_action_engine_v1",
            "conversation": {
                "qa_turns": 2,
                "roles": ["Operations Lead", "Finance Lead"],
                "demo": True,
                "change_rounds": 1,
                "close": "commitment",
                "stages": [
                    "context",
                    "pitch",
                    "qa",
                    "demo",
                    "change_round",
                    "close",
                ],
            },
            "run": {
                "mode": "dry-run",
                "budget_usd": 0.5,
                "brand_model": "gpt-4o-mini",
                "interviewer_model": "gpt-5-mini",
                "seed": 42,
                "repeats": 1,
                "max_parallel": 5,
            },
        }
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return raw if isinstance(raw, dict) else {}


def slugify(name: str) -> str:
    out = "".join(c if c.isalnum() else "_" for c in (name or "").lower())
    return out.strip("_")[:48] or "experiment"


def slugify_id(name: str, *, prefix: str = "") -> str:
    base = slugify(name)
    return f"{prefix}{base}" if prefix else base


class ExperimentExistsError(Exception):
    def __init__(self, name: str, suggested: str):
        self.name = name
        self.suggested = suggested
        super().__init__(
            f"Experiment {name!r} already exists. Save as new version "
            f"(suggested name: {suggested!r}) instead of overwriting."
        )


def experiment_exists(name: str) -> bool:
    slug = slugify(name)
    return (EXPERIMENTS / slug / "experiment.yaml").is_file()


def next_fresh_experiment_name(base: str) -> str:
    base = slugify(base)
    if not experiment_exists(base):
        return base
    n = 2
    while experiment_exists(f"{base}_{n}"):
        n += 1
    return f"{base}_{n}"


def prefill_wizard_cfg(source: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = dict(source) if source is not None else read_experiment_dict(last_experiment_yaml())
    cfg = dict(cfg)
    base = slugify(str(cfg.get("name") or "new_test"))
    cfg["name"] = next_fresh_experiment_name(base)
    return cfg


def write_experiment_yaml(
    cfg: dict[str, Any],
    *,
    as_new_version: bool = False,
) -> Path:
    name = slugify(str(cfg.get("name") or "experiment"))
    if experiment_exists(name):
        if as_new_version:
            name = next_fresh_experiment_name(name)
        else:
            raise ExperimentExistsError(name, next_fresh_experiment_name(name))
    cfg = dict(cfg)
    cfg["name"] = name
    folder = EXPERIMENTS / name
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "experiment.yaml"
    path.write_text(
        yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return path


def rough_live_usd(cfg: dict[str, Any]) -> float:
    brands = cfg.get("brands") or {}
    ids = brands.get("ids") if isinstance(brands, dict) else brands
    n = len(ids or [])
    stages = (cfg.get("conversation") or {}).get("stages") or [
        "context",
        "pitch",
        "qa",
        "demo",
        "close",
    ]
    return max(0.05, n * 0.04 * max(1, len(stages) / 4))


def estimate_cost(cfg: dict[str, Any]) -> str:
    """Human cost line for the New test page (INR + USD)."""
    mode = ((cfg.get("run") or {}).get("mode") or "dry-run").lower()
    brands = cfg.get("brands") or {}
    ids = brands.get("ids") if isinstance(brands, dict) else brands
    n = len(ids or [])
    budget = float((cfg.get("run") or {}).get("budget_usd") or 0)
    if mode == "dry-run":
        return "Practice — ₹0 / $0 API spend"
    rough = rough_live_usd(cfg)
    inr = rough * USD_TO_INR
    cap_inr = budget * USD_TO_INR
    return (
        f"Real — about ₹{inr:,.0f} (≈ ${rough:.2f}) · "
        f"max ₹{cap_inr:,.0f} (cap ${budget:.2f}) · {n} brands"
    )


def format_spend(usd: float | None) -> str:
    if usd is None:
        return "—"
    inr = float(usd) * USD_TO_INR
    return f"₹{inr:,.0f} (≈ ${float(usd):.2f})"


def list_experiment_defs() -> list[dict[str, Any]]:
    rows = []
    if not EXPERIMENTS.is_dir():
        return rows
    for path in sorted(EXPERIMENTS.glob("*/experiment.yaml")):
        cfg = read_experiment_dict(path)
        rows.append(
            {
                "id": path.parent.name,
                "path": path,
                "name": cfg.get("name") or path.parent.name,
                "cfg": cfg,
                "mtime": path.stat().st_mtime,
            }
        )
    rows.sort(key=lambda r: r["mtime"], reverse=True)
    return rows


def _proposal_title_lookup() -> dict[str, str]:
    """Cache library proposal titles once per process for list views."""
    cache = getattr(_proposal_title_lookup, "_cache", None)
    if cache is not None:
        return cache
    out: dict[str, str] = {}
    try:
        library = load_library_safe()
        out = {pid: prop.title for pid, prop in library.proposals.items()}
    except Exception:  # noqa: BLE001
        out = {}
    _proposal_title_lookup._cache = out  # type: ignore[attr-defined]
    return out


def _idea_title_from_meta(
    meta: dict[str, Any],
    cfg: dict[str, Any],
    *,
    proposal_titles: dict[str, str] | None = None,
) -> str:
    exp = meta.get("experiment") or cfg or {}
    proposal = exp.get("proposal")
    if isinstance(proposal, dict) and proposal.get("title"):
        return str(proposal["title"])
    prop = meta.get("proposal")
    if isinstance(prop, dict) and prop.get("title"):
        return str(prop["title"])
    if isinstance(proposal, str) and proposal:
        titles = proposal_titles if proposal_titles is not None else _proposal_title_lookup()
        if proposal in titles:
            return titles[proposal]
        return proposal.replace("_", " ").title()
    display = exp.get("display_name")
    if display:
        return str(display).split("·")[0].strip()
    return str(exp.get("name") or meta.get("run_id") or "Untitled test")


def list_runs(*, limit: int | None = None) -> list[dict[str, Any]]:
    """Lightweight run index — reads experiment.json only (no transcripts)."""
    rows: list[dict[str, Any]] = []
    if not EXPERIMENTS.is_dir():
        return rows
    proposal_titles = _proposal_title_lookup()
    for exp_json in EXPERIMENTS.glob("*/runs/*/experiment.json"):
        try:
            meta = json.loads(exp_json.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        run_dir = exp_json.parent
        exp_cfg = meta.get("experiment") or {}
        mode = (exp_cfg.get("run") or {}).get("mode")
        if not mode:
            mode = "live" if "live" in run_dir.name else "dry-run"
        brand_ids = meta.get("brand_ids") or []
        idea = _idea_title_from_meta(meta, exp_cfg, proposal_titles=proposal_titles)
        display = test_display_name(
            idea_title=idea,
            brand_count=len(brand_ids),
            created=meta.get("created_utc") or run_dir.name,
        )
        rows.append(
            {
                "run_id": meta.get("run_id") or run_dir.name,
                "experiment_id": run_dir.parent.parent.name,
                "run_dir": run_dir,
                "meta": meta,
                "state": meta.get("state") or "unknown",
                "created_utc": meta.get("created_utc") or "",
                "brand_ids": brand_ids,
                "mode": mode,
                "display_name": display,
                "idea_title": idea,
                "is_practice": str(mode).lower() == "dry-run",
            }
        )
    rows.sort(key=lambda r: r.get("created_utc") or r["run_id"], reverse=True)
    if limit is not None:
        return rows[: max(0, int(limit))]
    return rows


def one_line_result_fast(run_dir: Path, *, pass_score: int = 4) -> str:
    """One-line result without loading transcripts/events."""
    run_dir = Path(run_dir)
    closes: list[dict[str, Any]] = []
    close_path = run_dir / "close.json"
    if close_path.is_file():
        try:
            raw = json.loads(close_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                closes = [c for c in raw if isinstance(c, dict)]
        except ValueError:
            closes = []
    if not closes:
        brands_root = run_dir / "brands"
        if brands_root.is_dir():
            for bdir in brands_root.iterdir():
                cpath = bdir / "close.json"
                if not cpath.is_file():
                    continue
                try:
                    c = json.loads(cpath.read_text(encoding="utf-8"))
                except ValueError:
                    continue
                if isinstance(c, dict):
                    closes.append(c)
    if not closes:
        meta_path = run_dir / "experiment.json"
        state = "unknown"
        if meta_path.is_file():
            try:
                state = str(json.loads(meta_path.read_text(encoding="utf-8")).get("state") or "unknown")
            except ValueError:
                pass
        return f"Status: {state.replace('_', ' ')}"
    total = len(closes)
    pilots = 0
    for c in closes:
        answers = c.get("answers") or {}
        score = answers.get("pilot_score")
        try:
            if score is not None and int(score) >= pass_score:
                pilots += 1
        except (TypeError, ValueError):
            pass
    return f"{pilots} of {total} would pilot"


def load_run(run_dir: Path) -> dict[str, Any]:
    meta_path = run_dir / "experiment.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    usage = {}
    if (run_dir / "usage.json").is_file():
        usage = json.loads((run_dir / "usage.json").read_text(encoding="utf-8"))
    closes = []
    if (run_dir / "close.json").is_file():
        closes = json.loads((run_dir / "close.json").read_text(encoding="utf-8"))
    events: list[dict[str, Any]] = []
    ev_path = run_dir / "events.jsonl"
    if ev_path.is_file():
        for line in ev_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    events.append(json.loads(line))
                except ValueError:
                    continue
    brands: dict[str, dict[str, Any]] = {}
    brands_root = run_dir / "brands"
    if brands_root.is_dir():
        for bdir in sorted(brands_root.iterdir()):
            if not bdir.is_dir():
                continue
            transcript = bdir / "transcript.md"
            close = bdir / "close.json"
            brands[bdir.name] = {
                "dir": bdir,
                "transcript": transcript.read_text(encoding="utf-8")
                if transcript.is_file()
                else "",
                "close": json.loads(close.read_text(encoding="utf-8"))
                if close.is_file()
                else None,
            }
    followups_path = run_dir / "followups.json"
    followups = []
    if followups_path.is_file():
        followups = json.loads(followups_path.read_text(encoding="utf-8"))
    change_requests = []
    cr_path = run_dir / "change_requests.json"
    if cr_path.is_file():
        try:
            raw = json.loads(cr_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                change_requests = raw
            elif isinstance(raw, dict):
                change_requests = raw.get("items") or raw.get("requests") or []
        except ValueError:
            change_requests = []
    return {
        "run_dir": run_dir,
        "meta": meta,
        "usage": usage,
        "closes": closes,
        "events": events,
        "brands": brands,
        "followups": followups,
        "change_requests": change_requests,
    }


def append_followup(run_dir: Path, *, brand_id: str, question: str, author: str) -> None:
    path = run_dir / "followups.json"
    rows = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    rows.append(
        {
            "brand_id": brand_id,
            "question": question.strip(),
            "author": author.strip() or "teammate",
            "created_utc": datetime.now(timezone.utc).isoformat(),
        }
    )
    path.write_text(json.dumps(rows, indent=2), encoding="utf-8")


def zip_transcripts(run_dir: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        transcripts = run_dir / "transcripts"
        if transcripts.is_dir():
            for f in transcripts.glob("*.md"):
                zf.write(f, arcname=f.name)
        brands = run_dir / "brands"
        if brands.is_dir():
            for f in brands.glob("*/transcript.md"):
                zf.write(f, arcname=f"{f.parent.name}_transcript.md")
    return buf.getvalue()


def snapshot_library_file(kind: str, file_path: Path) -> Path | None:
    if not file_path.is_file():
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dest_dir = LIBRARY / "versions" / kind / file_path.stem
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{stamp}{file_path.suffix}"
    dest.write_bytes(file_path.read_bytes())
    return dest


def save_library_yaml(kind: str, file_path: Path, content: str) -> Path:
    snapshot_library_file(kind, file_path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(content, encoding="utf-8")
    return file_path


def _unique_library_stem(folder: Path, base: str) -> str:
    stem = slugify(base)[:40] or "item"
    candidate = stem
    n = 2
    while (folder / f"{candidate}.yaml").exists():
        candidate = f"{stem}_{n}"
        n += 1
    return candidate


def write_problem_yaml(fields: dict[str, Any], *, base_id: str | None = None) -> str:
    """Write a new problem YAML (never overwrite). Returns the new id."""
    library = load_library_safe()
    base = None
    if base_id and base_id in library.problems:
        base = library.problems[base_id].model_dump(mode="python")
    elif "fill_rate_otif" in library.problems:
        base = library.problems["fill_rate_otif"].model_dump(mode="python")
    else:
        base = next(iter(library.problems.values())).model_dump(mode="python")

    title = (fields.get("title") or fields.get("one_liner") or "Untitled problem").strip()
    folder = LIBRARY / "problems"
    new_id = _unique_library_stem(folder, title)
    pack = fields.get("pack", base.get("pack"))
    if fields.get("talk_only"):
        pack = None

    payload = dict(base)
    payload.update(
        {
            "id": new_id,
            "title": title,
            "one_liner": (fields.get("one_liner") or title).strip(),
            "summary": (fields.get("summary") or fields.get("one_liner") or title).strip(),
            "interview_focus": (
                fields.get("interview_focus")
                or fields.get("who_feels_it")
                or base.get("interview_focus")
                or ""
            ).strip(),
            "pack": pack,
        }
    )
    if fields.get("how_it_shows"):
        payload["summary"] = str(fields["how_it_shows"]).strip()
    if fields.get("how_measured"):
        focus = payload.get("interview_focus") or ""
        payload["interview_focus"] = (
            f"{focus}\nHow they'd measure it: {fields['how_measured']}".strip()
        )
    # Ensure known_features / slots_needed stay valid
    if not payload.get("known_features"):
        payload["known_features"] = ["Discovery conversation"]
    if not payload.get("slots_needed"):
        payload["slots_needed"] = ["channels", "sku_count", "warehouses", "primary_pain"]

    path = folder / f"{new_id}.yaml"
    path.write_text(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return new_id


def write_proposal_yaml(
    fields: dict[str, Any],
    *,
    problem_id: str,
    base_id: str | None = None,
) -> str:
    """Write a new proposal YAML (never overwrite). Returns the new id."""
    library = load_library_safe()
    if base_id and base_id in library.proposals:
        base = library.proposals[base_id].model_dump(mode="python")
    elif "lean_action_engine_v1" in library.proposals:
        base = library.proposals["lean_action_engine_v1"].model_dump(mode="python")
    else:
        base = next(iter(library.proposals.values())).model_dump(mode="python")

    title = (fields.get("title") or fields.get("pitch") or "Untitled idea").strip()
    # First line of pitch as short title if needed
    if "\n" in title:
        title = title.splitlines()[0].strip()[:80]
    folder = LIBRARY / "proposals"
    new_id = _unique_library_stem(folder, title)

    asks = fields.get("asks")
    if isinstance(asks, str):
        asks = [ln.strip("-• ").strip() for ln in asks.splitlines() if ln.strip()]
    if not asks:
        asks = list(base.get("asks") or []) or [
            "Would you pilot this?",
            "What would you pay per month?",
            "What data would you refuse to share?",
        ]

    payload = dict(base)
    payload.update(
        {
            "id": new_id,
            "title": title[:120],
            "problem_id": problem_id,
            "pitch": (fields.get("pitch") or title).strip(),
            "summary": (fields.get("summary") or fields.get("what_it_does") or title).strip(),
            "asks": asks,
            "explicitly_not_built": (
                fields.get("not_included")
                if isinstance(fields.get("not_included"), list)
                else [
                    ln.strip("-• ").strip()
                    for ln in str(fields.get("not_included") or "").splitlines()
                    if ln.strip()
                ]
                or base.get("explicitly_not_built")
                or ["tickets", "writebacks"]
            ),
        }
    )
    if not payload.get("capabilities"):
        payload["capabilities"] = [
            {"id": "C1", "name": "Core capability", "summary": payload["summary"]}
        ]
    if not payload.get("change_policy"):
        payload["change_policy"] = {
            "allowed": ["filters", "tab_order", "card_clarity", "export", "caveats"],
            "max_per_round": 2,
        }
    # Normalize capabilities to dicts
    caps = []
    for i, cap in enumerate(payload.get("capabilities") or []):
        if isinstance(cap, dict):
            caps.append(cap)
        else:
            caps.append({"id": f"C{i+1}", "name": str(cap), "summary": ""})
    payload["capabilities"] = caps

    path = folder / f"{new_id}.yaml"
    path.write_text(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return new_id


def auto_test_name(idea_title: str, brand_count: int, when: datetime | None = None) -> str:
    when = when or datetime.now()
    date_bit = when.strftime("%d %b").lstrip("0")
    title = (idea_title or "Untitled idea").strip().splitlines()[0][:60]
    return f"{title} · {brand_count} brands · {date_bit}"


def parse_transcript(md: str) -> list[dict[str, Any]]:
    """Parse transcript.md into chat turns with plain stage labels."""
    if not md:
        return []
    turns: list[dict[str, Any]] = []
    header_re = re.compile(
        r"^##\s*\[(?P<stage>[^\]]+)\]\s*turn\s+\d+\s*—\s*(?P<who>.+?)\s*$",
        re.MULTILINE,
    )
    matches = list(header_re.finditer(md))
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(md)
        body = md[start:end].strip()
        stage_raw = (m.group("stage") or "").strip().lower()
        who = (m.group("who") or "").strip()
        # Drop role parenthetical for display
        who_clean = re.sub(r"\s*\([^)]*\)\s*$", "", who).strip()
        is_fybud = who_clean.lower().startswith("fybud") or "interviewer" in who.lower() or "proposer" in who.lower()
        is_system = who_clean.lower() in ("lab", "system") or "system" in who.lower()
        turns.append(
            {
                "stage": stage_raw,
                "stage_label": stage_label(stage_raw),
                "speaker": who_clean,
                "text": body,
                "side": "system" if is_system else ("fybud" if is_fybud else "brand"),
            }
        )
    return turns


def _closes_from_run(data: dict[str, Any]) -> list[dict[str, Any]]:
    closes = list(data.get("closes") or [])
    if closes:
        return [c for c in closes if isinstance(c, dict)]
    out = []
    for bid, b in (data.get("brands") or {}).items():
        c = b.get("close")
        if isinstance(c, dict):
            c = dict(c)
            c.setdefault("brand_id", bid)
            out.append(c)
    return out


def one_line_result(data: dict[str, Any], *, pass_score: int = 4) -> str:
    closes = _closes_from_run(data)
    if not closes:
        state = (data.get("meta") or {}).get("state") or "unknown"
        return f"Status: {str(state).replace('_', ' ')}"
    total = len(closes)
    pilots = 0
    for c in closes:
        answers = c.get("answers") or {}
        score = answers.get("pilot_score")
        try:
            if score is not None and int(score) >= pass_score:
                pilots += 1
        except (TypeError, ValueError):
            pass
    return f"{pilots} of {total} would pilot"


def summarize_run(data: dict[str, Any], *, pass_score: int = 4) -> dict[str, Any]:
    """Headline metrics + objections + brand rows for the results page."""
    ensure_repo_on_path()
    closes = _closes_from_run(data)
    meta = data.get("meta") or {}
    exp_cfg = meta.get("experiment") or {}
    brand_ids = list(meta.get("brand_ids") or data.get("brands", {}).keys())

    brand_meta: dict[str, Any] = {}
    try:
        library = load_library_safe()
        for b in library.roster.brands:
            brand_meta[b.id] = b
    except Exception:  # noqa: BLE001
        library = None

    pilots = 0
    commit_counts = Counter()
    prices: list[str] = []
    price_nums: list[float] = []
    objections: list[tuple[str, str, str]] = []  # key, brand, quote
    brand_rows: list[dict[str, Any]] = []

    for c in closes:
        bid = c.get("brand_id") or "?"
        answers = c.get("answers") or {}
        score = answers.get("pilot_score")
        try:
            score_i = int(score) if score is not None else None
        except (TypeError, ValueError):
            score_i = None
        if score_i is not None and score_i >= pass_score:
            pilots += 1
        commit_raw = str(answers.get("commit_time_and_data") or "").strip().lower()
        if commit_raw in ("yes",):
            commit_counts["yes"] += 1
        elif commit_raw in ("no",):
            commit_counts["no"] += 1
        elif commit_raw:
            commit_counts["maybe"] += 1
        else:
            commit_counts["unknown"] += 1

        price = answers.get("price_amount") or answers.get("price_reaction") or ""
        if price:
            prices.append(str(price))
            nums = re.findall(r"[\d,.]+", str(price).replace(",", ""))
            if nums:
                try:
                    price_nums.append(float(nums[0]))
                except ValueError:
                    pass

        objection = str(answers.get("top_objection") or "").strip()
        if objection:
            key = normalize_phrase(objection) or objection.lower()[:60]
            objections.append((key, bid, objection))

        b = brand_meta.get(bid)
        brand_rows.append(
            {
                "brand_id": bid,
                "name": getattr(getattr(b, "identity", None), "name", None) or c.get("brand_name") or bid,
                "country": getattr(getattr(b, "identity", None), "country", None) or "—",
                "industry": getattr(getattr(b, "identity", None), "industry", None) or "—",
                "would_pilot": score_i,
                "commitment": commit_label(commit_raw or None),
                "price": str(price) if price else "—",
                "top_objection": objection or "—",
                "change_round_score": c.get("change_round_score"),
            }
        )

    # Brands with no close yet
    seen = {r["brand_id"] for r in brand_rows}
    for bid in brand_ids:
        if bid in seen:
            continue
        b = brand_meta.get(bid)
        brand_rows.append(
            {
                "brand_id": bid,
                "name": getattr(getattr(b, "identity", None), "name", None) or bid,
                "country": getattr(getattr(b, "identity", None), "country", None) or "—",
                "industry": getattr(getattr(b, "identity", None), "industry", None) or "—",
                "would_pilot": None,
                "commitment": "—",
                "price": "—",
                "top_objection": "—",
                "change_round_score": None,
            }
        )

    # Group objections
    grouped: dict[str, dict[str, Any]] = {}
    for key, bid, quote in objections:
        g = grouped.setdefault(key, {"brands": [], "quote": quote, "count": 0})
        if bid not in g["brands"]:
            g["brands"].append(bid)
        g["count"] += 1
    top_objections = sorted(grouped.values(), key=lambda g: -g["count"])

    total = len(closes) or len(brand_ids) or 0
    usd = (data.get("usage") or {}).get("usd")
    median_price = None
    if price_nums:
        price_nums_sorted = sorted(price_nums)
        mid = len(price_nums_sorted) // 2
        if len(price_nums_sorted) % 2:
            median_price = price_nums_sorted[mid]
        else:
            median_price = (price_nums_sorted[mid - 1] + price_nums_sorted[mid]) / 2

    return {
        "display_name": test_display_name(
            idea_title=_idea_title_from_meta(meta, exp_cfg),
            brand_count=len(brand_ids),
            created=meta.get("created_utc") or (data.get("run_dir") and Path(data["run_dir"]).name),
        ),
        "idea_title": _idea_title_from_meta(meta, exp_cfg),
        "pilots": pilots,
        "total": total,
        "commit": {
            "yes": commit_counts.get("yes", 0),
            "maybe": commit_counts.get("maybe", 0),
            "no": commit_counts.get("no", 0),
        },
        "prices": prices,
        "price_range": (
            f"{min(prices, key=len)} – {max(prices, key=len)}" if len(prices) > 1 else (prices[0] if prices else "—")
        ),
        "price_median": median_price,
        "cost": format_spend(usd if usd is not None else None),
        "cost_usd": usd,
        "top_objections": top_objections,
        "brand_rows": brand_rows,
        "one_liner": one_line_result(data, pass_score=pass_score),
        "mode": (exp_cfg.get("run") or {}).get("mode"),
        "pass_score": pass_score,
    }


def group_change_asks(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group change requests by ask text for the results page."""
    groups: dict[str, dict[str, Any]] = {}
    for item in items:
        ask = (item.get("ask") or item.get("summary") or item.get("change") or "").strip()
        if not ask:
            continue
        key = normalize_phrase(ask) or ask.lower()[:80]
        g = groups.setdefault(
            key,
            {"ask": ask, "brands": [], "count": 0, "items": []},
        )
        bid = item.get("brand_id")
        if bid and bid not in g["brands"]:
            g["brands"].append(bid)
        g["count"] += 1
        g["items"].append(item)
    return sorted(groups.values(), key=lambda g: -g["count"])


def load_fact_sheet_plain(brand_id: str, run_dir: Path | None = None) -> dict[str, Any]:
    """Return plain-language fact sheet slots + evidence for a brand."""
    paths = []
    if run_dir is not None:
        paths.append(Path(run_dir) / "fact_sheets" / f"{brand_id}.yaml")
    paths.append(LIBRARY / "brands" / "fact_sheets" / f"{brand_id}.yaml")
    for path in paths:
        if path.is_file():
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            return {
                "slots": raw.get("slots") or {},
                "evidence": raw.get("evidence") or {},
                "locked": bool(raw.get("locked")),
                "path": path,
            }
    return {"slots": {}, "evidence": {}, "locked": False, "path": None}


def demo_snapshot_text(run_dir: Path, brand_id: str) -> str:
    """Pull the demo system turn from transcript/events if present."""
    data = load_run(run_dir)
    b = (data.get("brands") or {}).get(brand_id) or {}
    turns = parse_transcript(b.get("transcript") or "")
    for t in turns:
        if t.get("stage") == "demo" and t.get("side") == "system":
            return t.get("text") or ""
    for e in data.get("events") or []:
        if e.get("brand_id") == brand_id and e.get("stage") == "demo" and e.get("role") == "system":
            return e.get("text") or ""
    return ""
