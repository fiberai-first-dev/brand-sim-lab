"""Review queue stores each concrete ask; merges only near-duplicate asks."""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import yaml

from lab.core import changes as changes_mod  # noqa: E402
from lab.core.builder import render_brief  # noqa: E402
from lab.core.changes import (  # noqa: E402
    PER_REQUEST_SCHEMA,
    asks_are_near_duplicates,
    item_run_labels,
    merge_change_requests,
)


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
        run="20261201_100000_live_2brands",
        rows=[
            {
                "schema": PER_REQUEST_SCHEMA,
                "type": "change",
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
                "schema": PER_REQUEST_SCHEMA,
                "type": "change",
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
                        "ask": (
                            "Please improve card_clarity with confidence % on each card and "
                            "enable CSV export of the top recommendations."
                        ),
                    },
                    {
                        "change": "export",
                        "sentence": "On Monthly KPIs the rows that show fill 88.1 can be exported as CSV.",
                        "ask": (
                            "Please improve card_clarity with confidence % on each card and "
                            "enable CSV export of the top recommendations."
                        ),
                    },
                ],
                "change_round_score": 3,
                "reaction": "ok",
            },
        ],
    )

    data = merge_change_requests(persist=True)
    items = data["items"]
    assert data["imported_run_ids"] == ["e1/20261201_100000_live_2brands"]
    assert len(items) == 2, [i.get("summary") for i in items]
    assert all(item.get("mode") == "live" for item in items)
    assert all(item.get("run_date") == "2026-12-01" for item in items)
    assert all(item_run_labels(item) == ["2026-12-01 · live"] for item in items)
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
        run="20261201_100000_live_2brands",
        rows=[
            {
                "schema": PER_REQUEST_SCHEMA,
                "type": "change",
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
        run="20261201_110000_live_2brands",
        rows=[
            {
                "schema": PER_REQUEST_SCHEMA,
                "type": "change",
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
    assert item["mode"] == "live"
    assert set(item_run_labels(item)) == {"2026-12-01 · live"}
    assert set(data["imported_run_ids"]) == {
        "e1/20261201_100000_live_2brands",
        "e2/20261201_110000_live_2brands",
    }


def test_refresh_imports_only_live_per_request_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(changes_mod, "EXPERIMENTS_ROOT", tmp_path / "experiments")
    review = tmp_path / "review" / "change_requests.yaml"
    monkeypatch.setattr(changes_mod, "REVIEW_PATH", review)
    review.parent.mkdir(parents=True)
    review.write_text(
        yaml.safe_dump(
            {
                "items": [
                    {
                        "id": "chg_old",
                        "type": "change",
                        "ask": "card_clarity, export, caveats",
                        "summary": "card_clarity, export, caveats",
                        "status": "approve",
                        "brand_ids": ["B01", "B02"],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    live_ask = "Please put a last-30-days filter on Monthly KPIs above fill 92.4."
    _write_run(
        tmp_path / "experiments",
        exp="dry_exp",
        run="20261129_175714_dry-run_2brands",
        rows=[
            {
                "schema": PER_REQUEST_SCHEMA,
                "type": "change",
                "brand_id": "B01",
                "request_text": "Dry-run ask that must not re-enter the queue.",
                "descriptions": [
                    {
                        "change": "filters",
                        "sentence": "On Monthly KPIs a filter sits above fill 92.4.",
                        "ask": "Dry-run ask that must not re-enter the queue.",
                    }
                ],
            }
        ],
    )
    _write_run(
        tmp_path / "experiments",
        exp="old_live",
        run="20261129_183254_live_2brands",
        rows=[
            {
                "brand_id": "B02",
                "request_text": "Please adjust card_clarity, export, and caveats.",
                "accepted": ["card_clarity", "export", "caveats"],
                "described_as": (
                    "Accepted (described as live for this reaction): "
                    "card_clarity, export, caveats. Nothing else accepted this round."
                ),
                "descriptions": [],
                "reaction": "looks good",
            }
        ],
    )
    _write_run(
        tmp_path / "experiments",
        exp="live_exp",
        run="20261201_120000_live_2brands",
        rows=[
            {
                "schema": PER_REQUEST_SCHEMA,
                "type": "change",
                "brand_id": "B01",
                "request_text": live_ask,
                "accepted": ["filters"],
                "descriptions": [
                    {
                        "change": "filters",
                        "sentence": "On Monthly KPIs a last-30-days filter sits above fill 92.4.",
                        "ask": live_ask,
                    }
                ],
                "described_change": "On Monthly KPIs a last-30-days filter sits above fill 92.4.",
                "reaction": "clearer",
                "change_round_score": 4,
            },
            {
                "schema": PER_REQUEST_SCHEMA,
                "type": "feature_request",
                "brand_id": "B02",
                "request_text": "Add an estimated impact field so we can gauge the ROI in rupees.",
                "accepted": [],
                "descriptions": [],
                "described_change": (
                    "We are declining this request (Add an estimated impact field so we can "
                    "gauge the ROI in rupees) because it is a new capability, not a presentation change."
                ),
                "decision": "declined",
            },
        ],
    )

    data = merge_change_requests(persist=True)
    asks = " ".join((item.get("ask") or "") for item in data["items"])
    assert "card_clarity, export" not in asks
    assert "Dry-run ask" not in asks
    assert "Nothing else accepted" not in asks
    assert data["imported_run_ids"] == ["live_exp/20261201_120000_live_2brands"]
    kinds = {item.get("type") for item in data["items"]}
    assert kinds == {"change", "feature_request"}
    feature = next(item for item in data["items"] if item["type"] == "feature_request")
    change = next(item for item in data["items"] if item["type"] == "change")
    assert "ROI in rupees" in feature["ask"]
    assert feature["run_date"] == "2026-12-01"
    assert feature["mode"] == "live"
    assert change["status"] == "open"
    assert item_run_labels(change) == ["2026-12-01 · live"]

    saved = yaml.safe_load(review.read_text(encoding="utf-8"))
    assert saved["imported_run_ids"] == ["live_exp/20261201_120000_live_2brands"]

    again = merge_change_requests(persist=True)
    assert len(again["items"]) == len(data["items"])
    assert sum(len(item["quotes"]) for item in again["items"]) == sum(
        len(item["quotes"]) for item in data["items"]
    )
