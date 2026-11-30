"""Merge brand change requests across runs into a host review queue."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

LAB_ROOT = Path(__file__).resolve().parents[1]
REVIEW_PATH = LAB_ROOT / "review" / "change_requests.yaml"
EXPERIMENTS_ROOT = LAB_ROOT / "experiments"

# Written by the change round after prompt 6b: one object per ask, with the
# brand's own words on each description. Older files are category bundles.
PER_REQUEST_SCHEMA = "per_request_v1"

_STATUSES = ("open", "approve", "reject", "later")
_KINDS = ("change", "feature_request")
_RUN_ID_RE = re.compile(
    r"^(?P<y>\d{4})(?P<m>\d{2})(?P<d>\d{2})_(?P<hms>\d{6})_(?P<mode>live|dry-run)(?:_|$)"
)


def _norm_key(text: str) -> str:
    low = re.sub(r"\s+", " ", (text or "").lower()).strip()
    # Drop soft punctuation so near-duplicates still match.
    low = re.sub(r"[^\w\s]", " ", low)
    low = re.sub(r"\s+", " ", low).strip()
    return low[:160]


def _stable_id(key: str) -> str:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
    return f"chg_{digest}"


def _token_set(text: str) -> set[str]:
    return {t for t in _norm_key(text).split() if len(t) > 2}


def asks_are_near_duplicates(a: str, b: str) -> bool:
    """True when two brand asks are the same request worded almost alike."""
    na, nb = _norm_key(a), _norm_key(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    # One is a short prefix/suffix of the other.
    if na in nb or nb in na:
        shorter, longer = (na, nb) if len(na) <= len(nb) else (nb, na)
        if len(shorter) >= 40 and len(shorter) / max(len(longer), 1) >= 0.7:
            return True
    ta, tb = _token_set(a), _token_set(b)
    if not ta or not tb:
        return False
    overlap = len(ta & tb) / max(len(ta | tb), 1)
    return overlap >= 0.78


def _ask_text(row: dict[str, Any]) -> str:
    return (
        row.get("request_text")
        or row.get("quote")
        or row.get("ask")
        or ""
    ).strip()


def _described_text(row: dict[str, Any]) -> str:
    described = (row.get("described_change") or "").strip()
    if described:
        return described
    descriptions = row.get("descriptions") if isinstance(row.get("descriptions"), list) else []
    sentences = [
        str(d.get("sentence") or "").strip()
        for d in descriptions
        if isinstance(d, dict) and d.get("sentence")
    ]
    if sentences:
        return " ".join(sentences)
    return (row.get("described_as") or "").strip()


def _summary_from_ask(ask: str, described: str) -> str:
    seed = ask or described
    flat = " ".join(seed.split())
    if not flat:
        return "change request"
    if len(flat) > 100:
        return flat[:99] + "…"
    return flat


def _load_queue() -> dict[str, Any]:
    if not REVIEW_PATH.is_file():
        return {"updated_utc": None, "items": []}
    raw = yaml.safe_load(REVIEW_PATH.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        return {"updated_utc": None, "items": []}
    raw.setdefault("items", [])
    return raw


def _save_queue(data: dict[str, Any]) -> Path:
    REVIEW_PATH.parent.mkdir(parents=True, exist_ok=True)
    data["updated_utc"] = datetime.now(timezone.utc).isoformat()
    REVIEW_PATH.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return REVIEW_PATH


def run_mode_and_date(run_dir: Path, run_id: str) -> tuple[str, str]:
    """Mode and YYYY-MM-DD for a run folder.

    ``experiment.json`` wins when it records ``run.mode``. The folder name
    ``YYYYMMDD_HHMMSS_live_…`` fills in anything the file omits.
    """
    mode = ""
    run_date = ""
    exp_path = run_dir / "experiment.json"
    if exp_path.is_file():
        try:
            meta = json.loads(exp_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = None
        if isinstance(meta, dict):
            experiment = meta.get("experiment") if isinstance(meta.get("experiment"), dict) else {}
            run = experiment.get("run") if isinstance(experiment.get("run"), dict) else {}
            mode = str(run.get("mode") or "").strip()
            created = str(meta.get("created_utc") or "")
            if len(created) >= 10 and created[4] == "-" and created[7] == "-":
                run_date = created[:10]
    match = _RUN_ID_RE.match(run_id or "")
    if match:
        if not run_date:
            run_date = f"{match.group('y')}-{match.group('m')}-{match.group('d')}"
        if not mode:
            mode = match.group("mode")
    return mode, run_date


def item_uses_per_request_schema(item: dict[str, Any]) -> bool:
    """True for the per-ask schema (explicit marker, or 6b descriptions with ask).

    Pre-6b rows only have a category list and a line like
    ``Accepted (described as live…): card_clarity, export``.
    """
    if not isinstance(item, dict):
        return False
    if str(item.get("schema") or "") == PER_REQUEST_SCHEMA:
        if str(item.get("type") or "change") == "feature_request":
            return bool(_ask_text(item))
        return True
    descriptions = item.get("descriptions")
    if not isinstance(descriptions, list) or not descriptions:
        return False
    if not _ask_text(item):
        return False
    for desc in descriptions:
        if not isinstance(desc, dict):
            return False
        if not str(desc.get("ask") or "").strip():
            return False
        if not str(desc.get("sentence") or "").strip():
            return False
        if not str(desc.get("change") or "").strip():
            return False
    described = str(item.get("described_as") or "").strip().lower()
    if described.startswith("accepted (described as live"):
        return False
    return True


def _row_kind(row: dict[str, Any]) -> str:
    kind = str(row.get("type") or "change")
    if kind not in _KINDS:
        return "change"
    return kind


def collect_run_change_requests() -> tuple[list[dict[str, Any]], list[str]]:
    """Live runs whose change_requests.json uses the per-request schema.

    Dry-runs and older category bundles are left out. The second value is the
    ``experiment/run_id`` keys of the runs that were imported.
    """
    rows: list[dict[str, Any]] = []
    imported: list[str] = []
    if not EXPERIMENTS_ROOT.is_dir():
        return rows, imported
    for cr in sorted(EXPERIMENTS_ROOT.glob("*/runs/*/change_requests.json")):
        run_dir = cr.parent
        run_id = run_dir.name
        exp_id = run_dir.parent.parent.name
        mode, run_date = run_mode_and_date(run_dir, run_id)
        if mode != "live":
            continue
        try:
            payload = json.loads(cr.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(payload, list) or not payload:
            continue
        dicts = [item for item in payload if isinstance(item, dict)]
        if len(dicts) != len(payload):
            continue
        if not all(item_uses_per_request_schema(item) for item in dicts):
            continue
        run_key = f"{exp_id}/{run_id}"
        if run_key not in imported:
            imported.append(run_key)
        try:
            source = str(cr.relative_to(LAB_ROOT))
        except ValueError:
            source = str(cr)
        for item in dicts:
            rows.append(
                {
                    **item,
                    "experiment_id": exp_id,
                    "run_id": run_id,
                    "run_date": run_date,
                    "mode": mode,
                    "source_path": source,
                }
            )
    return rows, imported


def item_run_labels(item: dict[str, Any]) -> list[str]:
    """``YYYY-MM-DD · live`` labels for the Changes page, one per distinct run."""
    labels: list[str] = []
    seen: set[str] = set()
    metas = item.get("run_meta") if isinstance(item.get("run_meta"), list) else []
    if not metas and (item.get("run_date") or item.get("mode")):
        metas = [{"run_date": item.get("run_date"), "mode": item.get("mode")}]
    for meta in metas:
        if not isinstance(meta, dict):
            continue
        date = str(meta.get("run_date") or "").strip()
        mode = str(meta.get("mode") or "").strip()
        label = " · ".join(part for part in (date, mode) if part)
        if label and label not in seen:
            seen.add(label)
            labels.append(label)
    return labels


def _find_bucket_key(
    ask: str, buckets: dict[str, dict[str, Any]], kind: str
) -> str | None:
    for key, bucket in buckets.items():
        if (bucket.get("type") or "change") != kind:
            continue
        if asks_are_near_duplicates(ask, bucket.get("ask") or bucket.get("summary") or ""):
            return key
        for quote in bucket.get("quotes") or []:
            if asks_are_near_duplicates(ask, quote.get("quote") or ""):
                return key
    return None


def merge_change_requests(*, persist: bool = True) -> dict[str, Any]:
    """One queue item per concrete ask; merge only near-duplicate asks across brands.

    Category lists like ``card_clarity, export`` are no longer the merge key —
    the brand's own ask (plus its described change) is.
    """
    existing = _load_queue()
    by_id = {str(it.get("id")): it for it in existing.get("items") or [] if it.get("id")}

    buckets: dict[str, dict[str, Any]] = {}
    rows, imported_run_ids = collect_run_change_requests()
    for row in rows:
        ask = _ask_text(row)
        described = _described_text(row)
        if not ask and not described:
            continue
        kind = _row_kind(row)
        match_key = _find_bucket_key(ask or described, buckets, kind)
        if match_key is None:
            norm = _norm_key(ask or described) or _norm_key(str(row.get("brand_id", "")))
            if not norm:
                continue
            key = f"{kind}:{norm}"
            # Prefer matching an existing host-decided item of the same kind.
            for old in by_id.values():
                if (old.get("type") or "change") != kind:
                    continue
                old_ask = old.get("ask") or old.get("summary") or ""
                if asks_are_near_duplicates(ask or described, old_ask):
                    old_norm = _norm_key(old_ask)
                    if old_norm:
                        key = f"{kind}:{old_norm}"
                    break
            bucket = {
                "id": _stable_id(key),
                "type": kind,
                "summary": _summary_from_ask(ask, described),
                "ask": ask or described,
                "status": "open",
                "brand_ids": [],
                "quotes": [],
                "runs": [],
                "run_meta": [],
                "accepted": [],
                "descriptions": [],
                "scores": [],
            }
            buckets[key] = bucket
        else:
            key = match_key
            bucket = buckets[key]

        bid = row.get("brand_id")
        if bid and bid not in bucket["brand_ids"]:
            bucket["brand_ids"].append(bid)

        accepted = row.get("accepted") or []
        if isinstance(accepted, list):
            for item in accepted:
                if item not in bucket["accepted"]:
                    bucket["accepted"].append(item)

        descriptions = row.get("descriptions") if isinstance(row.get("descriptions"), list) else []
        score = row.get("change_round_score")
        bucket["quotes"].append(
            {
                "brand_id": bid,
                "quote": ask,
                "ask": ask,
                "reaction": row.get("reaction") or "",
                "run_id": row.get("run_id"),
                "run_date": row.get("run_date") or "",
                "mode": row.get("mode") or "",
                "described_change": described,
                "descriptions": descriptions,
                "change_round_score": score,
                "type": kind,
            }
        )
        for desc in descriptions:
            if not isinstance(desc, dict):
                continue
            entry = {
                "change": desc.get("change") or "",
                "sentence": desc.get("sentence") or "",
                "ask": desc.get("ask") or ask,
                "brand_id": bid,
            }
            if entry["sentence"] and entry not in bucket["descriptions"]:
                bucket["descriptions"].append(entry)
        if described and not descriptions:
            stub = {
                "change": "",
                "sentence": described,
                "ask": ask,
                "brand_id": bid,
            }
            if stub not in bucket["descriptions"]:
                bucket["descriptions"].append(stub)
        if score is not None:
            bucket["scores"].append(
                {"brand_id": bid, "score": score, "run_id": row.get("run_id")}
            )
        run_ref = f"{row.get('experiment_id')}/{row.get('run_id')}"
        if run_ref not in bucket["runs"]:
            bucket["runs"].append(run_ref)
        meta = {
            "experiment_id": row.get("experiment_id") or "",
            "run_id": row.get("run_id") or "",
            "run_date": row.get("run_date") or "",
            "mode": row.get("mode") or "",
        }
        if meta not in bucket["run_meta"]:
            bucket["run_meta"].append(meta)

    items: list[dict[str, Any]] = []
    for key, bucket in buckets.items():
        dates = [m.get("run_date") for m in bucket.get("run_meta") or [] if m.get("run_date")]
        modes = [m.get("mode") for m in bucket.get("run_meta") or [] if m.get("mode")]
        bucket["run_date"] = dates[0] if dates else ""
        bucket["mode"] = modes[0] if len(set(modes)) == 1 else (modes[0] if modes else "")
        prior = None
        for old in by_id.values():
            if (old.get("type") or "change") != (bucket.get("type") or "change"):
                continue
            old_ask = old.get("ask") or old.get("summary") or ""
            if old.get("id") == bucket["id"] or asks_are_near_duplicates(
                bucket.get("ask") or "", old_ask
            ):
                prior = old
                break
        if prior and prior.get("status") in _STATUSES:
            bucket["status"] = prior["status"]
            bucket["id"] = prior["id"]
            if prior.get("host_note"):
                bucket["host_note"] = prior["host_note"]
        bucket["brand_count"] = len(bucket["brand_ids"])
        items.append(bucket)

    items.sort(key=lambda x: (-int(x.get("brand_count") or 0), x.get("summary") or ""))
    data = {"items": items, "imported_run_ids": list(imported_run_ids)}
    if persist:
        _save_queue(data)
    return data


def list_queue() -> list[dict[str, Any]]:
    data = _load_queue()
    if not data.get("items"):
        data = merge_change_requests(persist=True)
    return list(data.get("items") or [])


def set_item_status(item_id: str, status: str, *, host_note: str = "") -> dict[str, Any] | None:
    if status not in _STATUSES:
        raise ValueError(f"status must be one of {_STATUSES}")
    data = _load_queue()
    found = None
    for item in data.get("items") or []:
        if str(item.get("id")) == str(item_id):
            item["status"] = status
            if host_note:
                item["host_note"] = host_note
            found = item
            break
    if found is None:
        return None
    _save_queue(data)
    return found


def open_count() -> int:
    return sum(1 for it in list_queue() if it.get("status") == "open")
