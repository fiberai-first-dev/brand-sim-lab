"""Capability request queue — teammates request new product surface; you build in Cursor."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REQ_DIR = ROOT / "capability_requests"
REQ_DIR.mkdir(exist_ok=True)

PROBLEM_FAMILIES = [
    "stock availability",
    "allocation",
    "supplier delays",
    "appointments",
    "master-data validation",
    "picking",
    "expiry planning",
    "variant allocation",
    "other (new — needs factory build)",
]

STATUSES = ("open", "picked", "building", "ready_to_eval", "done", "wont_do")


def list_requests() -> list[dict]:
    out = []
    for f in sorted(REQ_DIR.glob("*.json"), reverse=True):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            continue
    return out


def save_request(req: dict) -> Path:
    path = REQ_DIR / f"{req['id']}.json"
    path.write_text(json.dumps(req, indent=2), encoding="utf-8")
    md = REQ_DIR / f"{req['id']}.md"
    md.write_text(render_cursor_brief(req), encoding="utf-8")
    return path


def create_request(
    *,
    title: str,
    requester: str,
    problem_family: str,
    brand_scope: str,
    success_rubric: str,
    in_scope: str,
    out_of_scope: str,
    notes: str = "",
) -> dict:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    slug = "".join(c if c.isalnum() else "_" for c in title.lower())[:40].strip("_")
    req = {
        "id": f"{stamp}_{slug or 'request'}",
        "title": title.strip(),
        "requester": requester.strip() or "teammate",
        "status": "open",
        "problem_family": problem_family,
        "brand_scope": brand_scope.strip(),
        "success_rubric": success_rubric.strip(),
        "in_scope": in_scope.strip(),
        "out_of_scope": out_of_scope.strip(),
        "notes": notes.strip(),
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "cursor_handoff": True,
    }
    save_request(req)
    return req


def update_status(req_id: str, status: str) -> dict | None:
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    path = REQ_DIR / f"{req_id}.json"
    if not path.exists():
        return None
    req = json.loads(path.read_text(encoding="utf-8"))
    req["status"] = status
    req["updated_utc"] = datetime.now(timezone.utc).isoformat()
    save_request(req)
    return req


def render_cursor_brief(req: dict) -> str:
    """Markdown brief you paste/open in Cursor when picking a request."""
    return f"""# Capability request: {req['title']}

**ID:** `{req['id']}`  
**Requester:** {req.get('requester', '')}  
**Status:** {req.get('status')}  
**Problem family:** {req.get('problem_family')}  
**Brand scope:** {req.get('brand_scope')}

## Success rubric
{req.get('success_rubric') or '_TBD_'}

## In scope
{req.get('in_scope') or '_TBD_'}

## Out of scope
{req.get('out_of_scope') or '_TBD_'}

## Notes
{req.get('notes') or '_none_'}

---

## Builder checklist (Cursor / software factory)

Implement behind a written contract. Do **not** expand Phase C into new features — Phase C only adjusts UI presentation.

1. If new problem family: add to `profile_schema.py` (`ProblemFamily`, `FAMILY_EXCEPTIONS`) and seed brands if needed.
2. Extend synthetic data in `lab/synthetic_generator/` for any new evidence fields.
3. Add / extend modules + playbooks in `packages/fybud_actions/` (deterministic; no LLM).
4. Map family → modules in `lab/satisfaction_loop.py` (`FAMILY_MODULES` / `FEATURE_TO_MODULES`).
5. Update Streamlit hub tabs only if presentation of new cards is required (`apps/brand_hub.py`).
6. Write or update a short build spec under `docs/`.
7. Dry-run: `python rerun_phase_c.py --from-run runs/20261108_120930_live_30brands --mode dry-run --brands 2`
8. Live pilot: `--mode live --brands 2 --budget-usd 3` then scale.
9. Mark this request `ready_to_eval` then `done` after a successful eval run.

Open this file in Cursor and ask the agent to implement against the checklist.
"""
