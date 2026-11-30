"""Merge brand change requests across runs into a host review queue."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

LAB_ROOT = Path(__file__).resolve().parents[1]
REVIEW_PATH = LAB_ROOT / "review" / "change_requests.yaml"
EXPERIMENTS_ROOT = LAB_ROOT / "experiments"

_STATUSES = ("open", "approve", "reject", "later")


def _norm_key(text: str) -> str:
    low = re.sub(r"\s+", " ", (text or "").lower()).strip()
    return low[:120]


def _stable_id(key: str) -> str:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
    return f"chg_{digest}"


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


def collect_run_change_requests() -> list[dict[str, Any]]:
    """Flatten change_requests.json from every experiment run folder."""
    rows: list[dict[str, Any]] = []
    if not EXPERIMENTS_ROOT.is_dir():
        return rows
    for cr in EXPERIMENTS_ROOT.glob("*/runs/*/change_requests.json"):
        try:
            import json

            payload = json.loads(cr.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(payload, list):
            continue
        run_id = cr.parent.name
        exp_id = cr.parent.parent.parent.name
        for item in payload:
            if not isinstance(item, dict):
                continue
            rows.append(
                {
                    **item,
                    "experiment_id": exp_id,
                    "run_id": run_id,
                    "source_path": str(cr.relative_to(LAB_ROOT)),
                }
            )
    return rows


def merge_change_requests(*, persist: bool = True) -> dict[str, Any]:
    """Group similar requests; preserve host decisions already on the queue."""
    existing = _load_queue()
    by_id = {str(it.get("id")): it for it in existing.get("items") or [] if it.get("id")}

    buckets: dict[str, dict[str, Any]] = {}
    for row in collect_run_change_requests():
        quote = (
            row.get("request_text")
            or row.get("quote")
            or row.get("described_as")
            or ""
        )
        accepted = row.get("accepted") or []
        key = _norm_key(
            "|".join(accepted) if accepted else quote
        ) or _norm_key(str(row.get("brand_id", "")))
        if not key:
            continue
        bucket = buckets.setdefault(
            key,
            {
                "id": _stable_id(key),
                "summary": (
                    ", ".join(accepted)
                    if accepted
                    else (quote[:80] + ("…" if len(quote) > 80 else ""))
                ),
                "status": "open",
                "brand_ids": [],
                "quotes": [],
                "runs": [],
                "accepted": list(accepted) if isinstance(accepted, list) else [],
                "descriptions": [],
                "scores": [],
            },
        )
        bid = row.get("brand_id")
        if bid and bid not in bucket["brand_ids"]:
            bucket["brand_ids"].append(bid)
        described = row.get("described_change") or row.get("described_as") or ""
        descriptions = row.get("descriptions") if isinstance(row.get("descriptions"), list) else []
        score = row.get("change_round_score")
        if quote or described or descriptions:
            bucket["quotes"].append(
                {
                    "brand_id": bid,
                    "quote": quote,
                    "reaction": row.get("reaction") or "",
                    "run_id": row.get("run_id"),
                    "described_change": described,
                    "descriptions": descriptions,
                    "change_round_score": score,
                }
            )
        for desc in descriptions:
            if isinstance(desc, dict) and desc not in bucket["descriptions"]:
                bucket["descriptions"].append(desc)
        if described and not descriptions:
            stub = {"change": "", "sentence": described, "brand_id": bid}
            if stub not in bucket["descriptions"]:
                bucket["descriptions"].append(stub)
        if score is not None:
            bucket["scores"].append(
                {"brand_id": bid, "score": score, "run_id": row.get("run_id")}
            )
        run_ref = f"{row.get('experiment_id')}/{row.get('run_id')}"
        if run_ref not in bucket["runs"]:
            bucket["runs"].append(run_ref)

    # Carry forward host status from previous merge
    items: list[dict[str, Any]] = []
    for key, bucket in buckets.items():
        prior = None
        for old in by_id.values():
            old_accepted = old.get("accepted") or []
            old_key = (
                _norm_key("|".join(str(a) for a in old_accepted))
                if isinstance(old_accepted, list) and old_accepted
                else _norm_key(old.get("summary") or "")
            )
            if old.get("id") == bucket["id"] or old_key == key:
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
    data = {"items": items}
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
