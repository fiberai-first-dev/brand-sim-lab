"""Review queue stores each concrete ask; merges only near-duplicate asks."""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lab.core import changes as changes_mod  # noqa: E402
from lab.core.builder import render_brief  # noqa: E402
from lab.core.changes import asks_are_near_duplicates, merge_change_requests  # noqa: E402


def _write_run(exp_root: Path, *, exp: str, run: str, rows: list[dict]) -> None:
    path = exp_root / exp / "runs" / run / "change_requests.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, indent=2), encoding="utf-8")


def test_different_asks_same_categories_stay_separate(tmp_path, monkeypatch):
    monkeypatch.setattr(changes_mod, "EXPERIMENTS_ROOT", tmp_path / "experiments")
    monkeypatch.setattr(changes_mod, "REVIEW_PATH", tmp_path / "review" / "change_requests.yaml")

    _write_run(
        tmp_path / "experiments",
        exp="e1",
        run="r1",
        rows=[
            {
                "brand_id": "B01",
                "request_text": (
                    "Please adjust filters to a last-30-days window and rename "
                    "insufficient_warehouse_stock to Stock Shortage at Warehouse."
                ),
                "accepted": ["filters", "card_clarity"],
                "described_change": (
                    "On Monthly KPIs a last-30-days filter sits above Avg accepted fill %: 92.4. "
                    "On Recommendations the card is labelled Stock Shortage at Warehouse."
                ),
                "descriptions": [
                    {
                        "change": "filters",
                        "sentence": "On Monthly KPIs a last-30-days filter sits above Avg accepted fill %: 92.4.",
                        "ask": "Please adjust filters to a last-30-days window…",
                    },
                    {
                        "change": "card_clarity",
                        "sentence": "On Recommendations the card is labelled Stock Shortage at Warehouse.",
                        "ask": "Please adjust filters to a last-30-days window…",
                    },
                ],
                "change_round_score": 4,
                "reaction": "clearer",
            },
            {
                "brand_id": "B02",
                "request_text": (
                    "Please improve card_clarity with confidence % on each card and "
                    "enable CSV export of the top recommendations."
                ),
                "accepted": ["card_clarity", "export"],
                "described_change": (
                    "On Recommendations each card shows confidence % next to fill 88.1. "
                    "On Monthly KPIs the rows that show fill 88.1 can be exported as CSV."
                ),
                "descriptions": [
                    {
                        "change": "card_clarity",
                        "sentence": "On Recommendations each card shows confidence % next to fill 88.1.",
                    },
                    {
                        "change": "export",
                        "sentence": "On Monthly KPIs the rows that show fill 88.1 can be exported as CSV.",
                    },
                ],
                "change_round_score": 3,
                "reaction": "ok",
            },
        ],
    )

    data = merge_change_requests(persist=True)
    items = data["items"]
    assert len(items) == 2, [i.get("summary") for i in items]
    summaries = " ".join(i.get("summary") or "" for i in items)
    assert "card_clarity, export" not in summaries
    assert "last-30-days" in summaries or "Stock Shortage" in summaries
    assert any("confidence" in (i.get("ask") or "") for i in items)

    brief = render_brief(items, pack="fill_rate")
    assert "last-30-days" in brief
    assert "Stock Shortage at Warehouse" in brief
    assert "confidence %" in brief
    assert "## card_clarity, export" not in brief


def test_near_duplicate_asks_merge_across_brands(tmp_path, monkeypatch):
    monkeypatch.setattr(changes_mod, "EXPERIMENTS_ROOT", tmp_path / "experiments")
    monkeypatch.setattr(changes_mod, "REVIEW_PATH", tmp_path / "review" / "change_requests.yaml")

    ask_b01 = "Please put Recommendations first and keep Avg accepted fill % visible."
    ask_b02 = "Please put Recommendations first and keep Avg accepted fill % visible!"
    assert asks_are_near_duplicates(ask_b01, ask_b02)

    _write_run(
        tmp_path / "experiments",
        exp="e1",
        run="r1",
        rows=[
            {
                "brand_id": "B01",
                "request_text": ask_b01,
                "accepted": ["tab_order"],
                "described_change": "Recommendations opens first and shows Avg accepted fill %: 92.4.",
                "descriptions": [
                    {
                        "change": "tab_order",
                        "sentence": "Recommendations opens first and shows Avg accepted fill %: 92.4.",
                    }
                ],
                "change_round_score": 4,
            }
        ],
    )
    _write_run(
        tmp_path / "experiments",
        exp="e2",
        run="r2",
        rows=[
            {
                "brand_id": "B02",
                "request_text": ask_b02,
                "accepted": ["tab_order"],
                "described_change": "Recommendations opens first and shows Avg accepted fill %: 88.1.",
                "descriptions": [
                    {
                        "change": "tab_order",
                        "sentence": "Recommendations opens first and shows Avg accepted fill %: 88.1.",
                    }
                ],
                "change_round_score": 5,
            }
        ],
    )

    data = merge_change_requests(persist=False)
    assert len(data["items"]) == 1
    item = data["items"][0]
    assert item["brand_count"] == 2
    assert set(item["brand_ids"]) == {"B01", "B02"}
    assert len(item["quotes"]) == 2
