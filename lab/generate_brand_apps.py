"""Brand App Factory — emit thin Streamlit shells for all brands with manifests."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
BRANDS = REPO / "brands"
APPS = REPO / "apps"

APP_TEMPLATE = '''"""Auto-generated thin brand app for {brand_name}. Shared logic lives in packages/fillrate_kit."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

BRAND_DIR = Path(__file__).resolve().parents[2] / "brands" / "{folder}"
DATA = BRAND_DIR / "data"
MANIFEST = json.loads((BRAND_DIR / "manifest.json").read_text(encoding="utf-8"))

st.set_page_config(page_title=MANIFEST["brand_name"] + " Fill Rate", layout="wide")
st.title(MANIFEST["brand_name"] + " — Fill Rate Lab")
st.caption(
    f"{{MANIFEST['region']}} · {{MANIFEST['industry']}} · Tier {{MANIFEST['tier']}} · "
    f"{{MANIFEST.get('arr_band_label', '')}}"
)
st.write("Enabled modules:", ", ".join(MANIFEST.get("enabled_modules", [])))

overview = DATA / "RCA_Channel_Overview.csv"
monthly = DATA / "Monthly_Channel_KPIs.csv"
po_sum = DATA / "RCA_Trade_PO_Summary.csv"
causes = DATA / "RCA_Trade_Causes.csv"

if overview.exists() and overview.stat().st_size:
    df = pd.read_csv(overview)
    st.subheader("Channel fill vs on-time (unit-based)")
    st.dataframe(df, use_container_width=True, hide_index=True)
    st.bar_chart(df.set_index("channel")[["accepted_fill_pct", "on_time_unit_fill_pct"]])
else:
    st.warning("No overview yet — run the experiment generator for this brand.")

tabs = st.tabs(["Monthly KPIs", "Trade PO RCA", "Causes", "Profile"])
with tabs[0]:
    if monthly.exists() and monthly.stat().st_size:
        st.dataframe(pd.read_csv(monthly), use_container_width=True, hide_index=True)
with tabs[1]:
    if po_sum.exists() and po_sum.stat().st_size:
        st.dataframe(pd.read_csv(po_sum), use_container_width=True, hide_index=True)
    else:
        st.info("No trade PO summary (brand may be consumer-channel only in this lite pack).")
with tabs[2]:
    if causes.exists() and causes.stat().st_size:
        st.dataframe(pd.read_csv(causes), use_container_width=True, hide_index=True)
with tabs[3]:
    prof = BRAND_DIR / "operating_profile.json"
    if prof.exists():
        st.json(json.loads(prof.read_text(encoding="utf-8")))

st.caption("Synthetic data for a fictional brand. Fill rate ≠ OTIF. Shared kit: packages/fillrate_kit.")
'''


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--all-with-manifests", action="store_true")
    args = p.parse_args()
    if not args.all_with_manifests:
        raise SystemExit("Use --all-with-manifests after consultant.py has written brand manifests")
    created = 0
    for folder in sorted(BRANDS.glob("B*_*")):
        man = folder / "manifest.json"
        if not man.exists():
            continue
        manifest = json.loads(man.read_text(encoding="utf-8"))
        app_dir = APPS / folder.name
        app_dir.mkdir(parents=True, exist_ok=True)
        (app_dir / "app.py").write_text(
            APP_TEMPLATE.format(brand_name=manifest["brand_name"], folder=folder.name),
            encoding="utf-8",
        )
        created += 1
        print(f"  app → {app_dir / 'app.py'}")
    print(f"Generated {created} brand apps under {APPS}")


if __name__ == "__main__":
    main()
