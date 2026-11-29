"""M4 — Optional append-only recommendation log (no ticket lifecycle)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path


def logging_enabled() -> bool:
    return os.getenv("ENABLE_RECOMMENDATION_LOG", "false").lower() in {"1", "true", "yes"}


def _key(rec: dict) -> str:
    raw = "|".join(
        [
            str(rec.get("brand_id")),
            str(rec.get("flag_id")),
            str((rec.get("action") or {}).get("playbook_id")),
            str(rec.get("config_version")),
            str(rec.get("input_snapshot_hash")),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def append_recommendation_log(path: Path, rec: dict, feedback: str | None = None) -> bool:
    if not logging_enabled():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    idem = _key(rec)
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if obj.get("idempotency_key") == idem:
                return False
    entry = {
        "idempotency_key": idem,
        "recommendation_id": rec.get("recommendation_id"),
        "brand_id": rec.get("brand_id"),
        "flag_id": rec.get("flag_id"),
        "playbook_id": (rec.get("action") or {}).get("playbook_id"),
        "priority": (rec.get("priority") or {}).get("score"),
        "config_version": rec.get("config_version"),
        "feedback": feedback,
    }
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return True
