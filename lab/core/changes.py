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
            try:
                source = str(cr.relative_to(LAB_ROOT))
            except ValueError:
                source = str(cr)
            rows.append(
                {
                    **item,
                    "experiment_id": exp_id,
                    "run_id": run_id,
                    "source_path": source,
                }
            )
    return rows


def _find_bucket_key(ask: str, buckets: dict[str, dict[str, Any]]) -> str | None:
    for key, bucket in buckets.items():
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
    for row in collect_run_change_requests():
        ask = _ask_text(row)
        described = _described_text(row)
        if not ask and not described:
            continue
        match_key = _find_bucket_key(ask or described, buckets)
        if match_key is None:
            key = _norm_key(ask or described) or _norm_key(str(row.get("brand_id", "")))
            if not key:
                continue
            # Prefer matching an existing host-decided item by ask text.
            for old in by_id.values():
                old_ask = old.get("ask") or old.get("summary") or ""
                if asks_are_near_duplicates(ask or described, old_ask):
                    key = _norm_key(old_ask) or key
                    break
            bucket = {
                "id": _stable_id(key),
                "summary": _summary_from_ask(ask, described),
                "ask": ask or described,
                "status": "open",
                "brand_ids": [],
                "quotes": [],
                "runs": [],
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
                "described_change": described,
                "descriptions": descriptions,
                "change_round_score": score,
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

    items: list[dict[str, Any]] = []
    for key, bucket in buckets.items():
        prior = None
        for old in by_id.values():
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
