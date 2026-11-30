"""Cheap one-shot tidy-up: rough notes → structured problem / idea fields."""
from __future__ import annotations

import json
import os
import re
from typing import Any


def _client():
    from openai import OpenAI

    key = (os.environ.get("OPENAI_API_KEY", "") or "").strip()
    if not key or key == "replace_with_your_api_key":
        return None
    return OpenAI(api_key=key, timeout=60, max_retries=1)


def tidy_problem(notes: str) -> dict[str, str]:
    """Return title, one_liner, who_feels_it, how_it_shows, how_measured."""
    notes = (notes or "").strip()
    if not notes:
        return {}
    client = _client()
    if client is None:
        return _heuristic_problem(notes)
    instructions = (
        "You tidy rough ops notes into a short structured problem brief. "
        "Return ONLY compact JSON with keys: title, one_liner, who_feels_it, "
        "how_it_shows, how_measured. No markdown."
    )
    try:
        from lab.core.llm import BudgetMeter, live_call

        text, _, _, _ = live_call(
            client,
            model="gpt-4o-mini",
            instructions=instructions,
            input_text=notes,
            max_output=400,
            meter=BudgetMeter(0.05),
            reasoning_effort=None,
        )
        return _parse_json_fields(
            text,
            ("title", "one_liner", "who_feels_it", "how_it_shows", "how_measured"),
        ) or _heuristic_problem(notes)
    except Exception:  # noqa: BLE001
        return _heuristic_problem(notes)


def tidy_idea(notes: str) -> dict[str, str]:
    """Return title, pitch, what_it_does, not_included, asks (newline list)."""
    notes = (notes or "").strip()
    if not notes:
        return {}
    client = _client()
    if client is None:
        return _heuristic_idea(notes)
    instructions = (
        "You tidy rough product notes into a short structured idea brief for "
        "brand interviews. Return ONLY compact JSON with keys: title, pitch, "
        "what_it_does, not_included (string, bullet-ish), asks (string, one "
        "question per line: pilot, price, data). No markdown fences."
    )
    try:
        from lab.core.llm import BudgetMeter, live_call

        text, _, _, _ = live_call(
            client,
            model="gpt-4o-mini",
            instructions=instructions,
            input_text=notes,
            max_output=500,
            meter=BudgetMeter(0.05),
            reasoning_effort=None,
        )
        return _parse_json_fields(
            text,
            ("title", "pitch", "what_it_does", "not_included", "asks"),
        ) or _heuristic_idea(notes)
    except Exception:  # noqa: BLE001
        return _heuristic_idea(notes)


def _parse_json_fields(text: str, keys: tuple[str, ...]) -> dict[str, str]:
    raw = (text or "").strip()
    if not raw:
        return {}
    # Strip fences if the model ignored instructions
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if not m:
            return {}
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, str] = {}
    for k in keys:
        v = data.get(k)
        if v is None:
            continue
        if isinstance(v, list):
            out[k] = "\n".join(str(x) for x in v)
        else:
            out[k] = str(v).strip()
    return out


def _heuristic_problem(notes: str) -> dict[str, str]:
    lines = [ln.strip() for ln in notes.splitlines() if ln.strip()]
    title = lines[0][:80] if lines else "Untitled problem"
    return {
        "title": title,
        "one_liner": lines[0] if lines else title,
        "who_feels_it": lines[1] if len(lines) > 1 else "",
        "how_it_shows": "\n".join(lines[2:4]) if len(lines) > 2 else notes,
        "how_measured": lines[-1] if len(lines) > 3 else "",
    }


def _heuristic_idea(notes: str) -> dict[str, str]:
    lines = [ln.strip() for ln in notes.splitlines() if ln.strip()]
    title = lines[0][:80] if lines else "Untitled idea"
    return {
        "title": title,
        "pitch": notes,
        "what_it_does": "\n".join(lines[1:3]) if len(lines) > 1 else notes,
        "not_included": "",
        "asks": "Would you pilot this?\nWhat would you pay per month?\nWhat data would you refuse to share?",
    }
