"""Read/write experiment.yaml and scan v2 run folders for the webapp."""
from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

WEBAPP = Path(__file__).resolve().parent
LAB = WEBAPP.parent
REPO = LAB.parent
EXPERIMENTS = LAB / "experiments"
LIBRARY = LAB / "library"

STAGE_LABELS = {
    "context": "Context",
    "pitch": "Pitch",
    "qa": "Q&A",
    "demo": "Demo",
    "change_round": "Feedback",
    "close": "Close",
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
    """Most recently modified experiment.yaml under lab/experiments/."""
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
            "name": "new_experiment",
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


class ExperimentExistsError(Exception):
    """Raised when writing would overwrite an existing experiment folder."""

    def __init__(self, name: str, suggested: str):
        self.name = name
        self.suggested = suggested
        super().__init__(
            f"Experiment {name!r} already exists. Save as new version "
            f"(suggested name: {suggested!r}) instead of overwriting."
        )


def experiment_exists(name: str) -> bool:
    """True when lab/experiments/<slug>/experiment.yaml is already on disk."""
    slug = slugify(name)
    return (EXPERIMENTS / slug / "experiment.yaml").is_file()


def next_fresh_experiment_name(base: str) -> str:
    """Return ``base`` if free, else ``base_2``, ``base_3``, … until unused."""
    base = slugify(base)
    if not experiment_exists(base):
        return base
    n = 2
    while experiment_exists(f"{base}_{n}"):
        n += 1
    return f"{base}_{n}"


def prefill_wizard_cfg(source: dict[str, Any] | None = None) -> dict[str, Any]:
    """Copy settings from ``source`` (or last experiment) with a fresh unused name."""
    cfg = dict(source) if source is not None else read_experiment_dict(last_experiment_yaml())
    cfg = dict(cfg)
    base = slugify(str(cfg.get("name") or "new_experiment"))
    # Always bump when the base already exists (typical when copying the last run).
    cfg["name"] = next_fresh_experiment_name(base)
    return cfg


def write_experiment_yaml(
    cfg: dict[str, Any],
    *,
    as_new_version: bool = False,
) -> Path:
    """Write experiment.yaml under lab/experiments/<name>/.

    Never overwrites an existing folder. If the name is taken, pass
    ``as_new_version=True`` to allocate ``name_2`` / ``name_3`` / … instead.
    """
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


def estimate_cost(cfg: dict[str, Any]) -> str:
    mode = ((cfg.get("run") or {}).get("mode") or "dry-run").lower()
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
    budget = float((cfg.get("run") or {}).get("budget_usd") or 0)
    if mode == "dry-run":
        return f"Practice mode — $0 API spend (cap ${budget:.2f})"
    rough = max(0.05, n * 0.04 * max(1, len(stages) / 4))
    return f"About ${rough:.2f} estimated · hard cap ${budget:.2f} · {n} brands"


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


def list_runs() -> list[dict[str, Any]]:
    """All v2 runs under experiments/*/runs/*."""
    rows: list[dict[str, Any]] = []
    if not EXPERIMENTS.is_dir():
        return rows
    for exp_json in EXPERIMENTS.glob("*/runs/*/experiment.json"):
        try:
            meta = json.loads(exp_json.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        run_dir = exp_json.parent
        rows.append(
            {
                "run_id": meta.get("run_id") or run_dir.name,
                "experiment_id": run_dir.parent.parent.name,
                "run_dir": run_dir,
                "meta": meta,
                "state": meta.get("state") or "unknown",
                "created_utc": meta.get("created_utc") or "",
                "brand_ids": meta.get("brand_ids") or [],
                "mode": (meta.get("experiment") or {}).get("run", {}).get("mode"),
            }
        )
    rows.sort(key=lambda r: r.get("created_utc") or "", reverse=True)
    return rows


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
    return {
        "run_dir": run_dir,
        "meta": meta,
        "usage": usage,
        "closes": closes,
        "events": events,
        "brands": brands,
        "followups": followups,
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


def stage_label(stage: str) -> str:
    return STAGE_LABELS.get(stage, stage.replace("_", " ").title())


def snapshot_library_file(kind: str, file_path: Path) -> Path | None:
    """Copy current file into library/versions/<kind>/<stem>/<stamp>.yaml."""
    if not file_path.is_file():
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dest_dir = LIBRARY / "versions" / kind / file_path.stem
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{stamp}{file_path.suffix}"
    dest.write_bytes(file_path.read_bytes())
    return dest


def save_library_yaml(kind: str, file_path: Path, content: str) -> Path:
    """Version the previous file, then write new content (never silent overwrite)."""
    snapshot_library_file(kind, file_path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(content, encoding="utf-8")
    return file_path
