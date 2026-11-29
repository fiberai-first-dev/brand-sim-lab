"""Score brands after a run and emit manifests + build queue (depth tiers)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from profile_schema import FAMILY_EXCEPTIONS, infer_channel_type

ROOT = Path(__file__).resolve().parent
BRANDS_ROOT = ROOT.parent / "brands"

MODULE_MAP = {
    "stock availability": ["core_fillrate", "trade_po_rca", "consumer_order_rca", "otif_service"],
    "allocation": ["core_fillrate", "trade_po_rca", "consumer_order_rca", "variant_allocation", "otif_service"],
    "supplier delays": ["core_fillrate", "sto_transfers", "otif_service"],
    "appointments": ["core_fillrate", "trade_po_rca", "appointments", "otif_service"],
    "master-data validation": ["core_fillrate", "trade_po_rca", "commercial_validation"],
    "picking": ["core_fillrate", "trade_po_rca", "picking_exceptions"],
    "expiry planning": ["core_fillrate", "expiry_replenishment", "otif_service"],
    "variant allocation": ["core_fillrate", "variant_allocation", "consumer_order_rca"],
}


def score_brand(brand: dict, review: dict, profile: dict) -> dict:
    family = brand.get("seeded_problem_family", "stock availability")
    # Severity from claimed fills
    fills = profile.get("channel_fills", [])
    if fills:
        avg_acc = sum(c["usual_accepted_fill_pct"] for c in fills) / len(fills)
        severity = max(0, min(25, (98 - avg_acc) * 2.5))
    else:
        severity = 15
    fit = 20 if family in MODULE_MAP else 10
    # Actionability: has success metric + features
    action = 10
    if review.get("success_metric"):
        action += 5
    if review.get("features"):
        action += 5
    data_ready = 12 if profile else 5
    if (BRANDS_ROOT / f"{brand['id']}_{brand['name']}" / "data" / "DATASET_MANIFEST.json").exists():
        data_ready = 15
    willing = 8
    objections = review.get("objections") or []
    if objections and "reject" not in " ".join(objections).lower():
        willing = 10
    learning = 8 if brand.get("region") != "India" else 6
    total = round(severity + fit + action + data_ready + willing + learning, 1)
    return {
        "brand_id": brand["id"],
        "brand_name": brand["name"],
        "region": brand["region"],
        "industry": brand["industry"],
        "problem_family": family,
        "dimensions": {
            "severity": round(severity, 1),
            "fybud_fit": fit,
            "actionability": action,
            "data_readiness": data_ready,
            "willingness": willing,
            "portfolio_learning": learning,
        },
        "total": total,
    }


def assign_tiers(scored: list[dict], top_a: int = 3, top_b: int = 10) -> list[dict]:
    ranked = sorted(scored, key=lambda x: -x["total"])
    # Diversity: prefer not flooding Tier A with one region/family
    tier_a: list[dict] = []
    region_count: dict[str, int] = {}
    family_count: dict[str, int] = {}
    for row in ranked:
        if len(tier_a) >= top_a:
            break
        if region_count.get(row["region"], 0) >= 2:
            continue
        if family_count.get(row["problem_family"], 0) >= 2:
            continue
        row = dict(row)
        row["tier"] = "A"
        tier_a.append(row)
        region_count[row["region"]] = region_count.get(row["region"], 0) + 1
        family_count[row["problem_family"]] = family_count.get(row["problem_family"], 0) + 1
    a_ids = {r["brand_id"] for r in tier_a}
    rest = [r for r in ranked if r["brand_id"] not in a_ids]
    out = list(tier_a)
    for i, row in enumerate(rest):
        row = dict(row)
        row["tier"] = "B" if i < top_b else "C"
        out.append(row)
    return out


def write_manifest(brand: dict, profile: dict, tier: str, score_row: dict):
    family = brand.get("seeded_problem_family", "stock availability")
    modules = MODULE_MAP.get(family, ["core_fillrate", "otif_service"])
    # Always include core
    if "core_fillrate" not in modules:
        modules = ["core_fillrate"] + modules
    folder = BRANDS_ROOT / f"{brand['id']}_{brand['name']}"
    folder.mkdir(parents=True, exist_ok=True)
    manifest = {
        "brand_id": brand["id"],
        "brand_name": brand["name"],
        "region": brand["region"],
        "country": brand["country"],
        "industry": brand["industry"],
        "tier": tier,
        "score": score_row["total"],
        "enabled_modules": modules,
        "channels": brand["channels"],
        "channel_types": [infer_channel_type(c) for c in brand["channels"]],
        "arr_band_label": brand.get("arr_band_label") or profile.get("arr_band_label"),
        "data_path": f"brands/{brand['id']}_{brand['name']}/data",
        "exception_types": FAMILY_EXCEPTIONS.get(family, []),
    }
    (folder / "manifest.yaml").write_text(
        # YAML-ish without PyYAML dependency
        "\n".join(
            [
                f"brand_id: {manifest['brand_id']}",
                f"brand_name: {manifest['brand_name']}",
                f"region: {manifest['region']}",
                f"country: {manifest['country']}",
                f"industry: \"{manifest['industry']}\"",
                f"tier: {manifest['tier']}",
                f"score: {manifest['score']}",
                f"arr_band_label: \"{manifest['arr_band_label']}\"",
                f"data_path: {manifest['data_path']}",
                "enabled_modules:",
                *[f"  - {m}" for m in modules],
                "channels:",
                *[f"  - \"{c}\"" for c in brand["channels"]],
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--run-dir", required=True, help="Path to runs/<timestamp>_… folder")
    p.add_argument("--top-a", type=int, default=3)
    p.add_argument("--top-b", type=int, default=10)
    args = p.parse_args()
    run_dir = Path(args.run_dir)
    brands = {b["id"]: b for b in json.loads((ROOT / "brands.json").read_text(encoding="utf-8"))}
    reviews = json.loads((run_dir / "brand_reviews.json").read_text(encoding="utf-8"))
    scored = []
    for rev in reviews:
        bid = rev["brand_id"]
        brand = brands[bid]
        prof_path = run_dir / "profiles" / f"{bid}_operating_profile.json"
        profile = json.loads(prof_path.read_text(encoding="utf-8")) if prof_path.exists() else {}
        scored.append(score_brand(brand, rev, profile))
    ranked = assign_tiers(scored, top_a=args.top_a, top_b=args.top_b)
    manifests = []
    for row in ranked:
        brand = brands[row["brand_id"]]
        prof_path = run_dir / "profiles" / f"{row['brand_id']}_operating_profile.json"
        profile = json.loads(prof_path.read_text(encoding="utf-8")) if prof_path.exists() else {}
        manifests.append(write_manifest(brand, profile, row["tier"], row))
    out = {
        "build_queue": ranked,
        "note": "Tier A/B/C = data/module depth. All brands get an app via factory.",
    }
    (run_dir / "brand_priority.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"Wrote {run_dir / 'brand_priority.json'}")
    for row in ranked[:8]:
        print(f"  {row['tier']} {row['brand_id']} {row['brand_name']}: {row['total']}")


if __name__ == "__main__":
    main()
