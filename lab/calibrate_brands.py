"""Add growth-stage ARR / currency calibration fields onto brands.json."""
from __future__ import annotations

import json
from pathlib import Path

from profile_schema import REGION_META, profile_from_brand_seed

ROOT = Path(__file__).resolve().parent


def main():
    path = ROOT / "brands.json"
    brands = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for b in brands:
        meta = REGION_META.get(b["region"], REGION_META["Asia-Pacific"])
        prof = profile_from_brand_seed(b, data_tier="B")
        b = dict(b)
        b["customer_maturity"] = "growth"
        b["currency"] = meta["currency"]
        b["arr_band_label"] = meta["label"]
        b["arr_local"] = prof.arr_local
        b["sku_count_seed"] = prof.sku_count
        b["warehouse_count_seed"] = prof.warehouse_count
        out.append(b)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Calibrated {len(out)} brands → {path}")
    by_region = {}
    for b in out:
        by_region.setdefault(b["region"], []).append(b["arr_local"])
    for region, vals in by_region.items():
        print(f"  {region}: n={len(vals)} ARR mid≈{sum(vals)/len(vals):,.0f} {REGION_META.get(region, {}).get('currency','')}")


if __name__ == "__main__":
    main()
