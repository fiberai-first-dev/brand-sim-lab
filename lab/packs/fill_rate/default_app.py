"""Single Streamlit hub — switch across all brand fill-rate apps via dropdown.

Set ``BRAND_DIR`` to one brand data folder
(``lab/library/brands/data/<id>/<problem>/``) to skip the dropdown and render
only that brand. The lab snapshot runner uses this.

Run from repo root or apps/:
  streamlit run apps/brand_hub.py

Respects per-brand `ui_config.json` written by Phase C feedback iterations
(presentation adjustments only — no new product features).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

# lab/packs/fill_rate/default_app.py → repo root
REPO = Path(__file__).resolve().parents[3]
BRANDS = REPO / "brands"
# Prefer the in-pack fybud_actions; fall back to packages/ shim for older callers.
_PACK_ROOT = Path(__file__).resolve().parent
_PACKAGES_SHIM = REPO / "packages"
for _p in (_PACK_ROOT, _PACKAGES_SHIM):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

DEFAULT_TAB_ORDER = [
    "Monthly KPIs",
    "Trade PO RCA",
    "PO lines / waterfall",
    "Causes",
    "Recommendations",
    "Outcomes",
    "Profile",
    "Manifest",
]

_MANIFEST_KEYS = (
    "brand_id",
    "brand_name",
    "region",
    "country",
    "industry",
    "tier",
    "score",
    "arr_band_label",
    "channels",
    "enabled_modules",
    "currency",
)


def brand_dir_from_env() -> Path | None:
    """``BRAND_DIR`` when set — that brand's data folder, and only that brand."""
    raw = os.environ.get("BRAND_DIR", "").strip().strip('"')
    if not raw:
        return None
    return Path(raw)


def _empty(value: object) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _manifest_for(brand_dir: Path) -> dict:
    """Identity for a pinned folder.

    Library packs store ``DATASET_MANIFEST.json`` plus ``operating_profile.json``
    next to the CSVs. Older ``brands/`` folders store ``manifest.json``.
    """
    man: dict = {}
    for name in ("manifest.json", "DATASET_MANIFEST.json"):
        path = brand_dir / name
        if path.is_file() and path.stat().st_size:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                man = loaded
                break
    profile_path = brand_dir / "operating_profile.json"
    profile: dict = {}
    if profile_path.is_file() and profile_path.stat().st_size:
        loaded = json.loads(profile_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            profile = loaded
    for key in _MANIFEST_KEYS:
        if _empty(man.get(key)) and not _empty(profile.get(key)):
            man[key] = profile[key]
    if _empty(man.get("brand_id")):
        parent = brand_dir.parent.name
        if parent.startswith("B") and parent[1:].isdigit():
            man["brand_id"] = parent
        else:
            man["brand_id"] = brand_dir.name
    if _empty(man.get("brand_name")):
        man["brand_name"] = man["brand_id"]
    return man


def _brand_record(folder: Path, man: dict) -> dict:
    brand_id = man.get("brand_id") or folder.name.split("_")[0]
    brand_name = man.get("brand_name") or folder.name
    return {
        "folder": folder.name,
        "brand_id": brand_id,
        "brand_name": brand_name,
        "region": man.get("region", ""),
        "country": man.get("country", ""),
        "industry": man.get("industry", ""),
        "tier": man.get("tier", ""),
        "score": man.get("score", 0),
        "label": (
            f"{brand_id} — {brand_name} "
            f"({man.get('region', '')} · Tier {man.get('tier', '?')})"
        ),
        "manifest": man,
        "path": folder,
    }


def _has_table(folder: Path) -> bool:
    if not folder.is_dir():
        return False
    for name in ("RCA_Channel_Overview.csv", "Monthly_Channel_KPIs.csv"):
        path = folder / name
        if path.is_file() and path.stat().st_size > 0:
            return True
    return False


def resolve_data_dir(brand_dir: Path) -> Path:
    """CSVs live in ``brand_dir/data`` (hub folders) or in ``brand_dir`` itself (library packs)."""
    nested = brand_dir / "data"
    if _has_table(nested):
        return nested
    return brand_dir


def list_brands() -> list[dict]:
    rows = []
    for folder in sorted(BRANDS.glob("B*_*")):
        man_path = folder / "manifest.json"
        if not man_path.exists():
            continue
        man = json.loads(man_path.read_text(encoding="utf-8"))
        rows.append(_brand_record(folder, man))
    tier_rank = {"A": 0, "B": 1, "C": 2}
    rows.sort(key=lambda r: (tier_rank.get(r["tier"], 9), -float(r.get("score") or 0), r["brand_id"]))
    return rows


def load_ui_config(brand_dir: Path) -> dict:
    path = brand_dir / "ui_config.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {
        "tab_order": list(DEFAULT_TAB_ORDER),
        "landing_tab": "Monthly KPIs",
        "causes_channel_filter": False,
        "causes_confidence_filter": False,
        "causes_sku_search": False,
        "compact_tables": False,
        "show_priority_component_breakdown": False,
        "rec_card_expand_rationale": False,
        "highlight_data_gaps": True,
        "outcomes_noncausal_banner": True,
        "export_recommendations_csv": False,
        "show_owner_needs_review_badge": True,
        "hide_dense_profile_by_default": False,
    }


def load_lean_payload(brand_dir: Path, man: dict, data: Path):
    lean_path = brand_dir / "lean_recommendations.json"
    if lean_path.exists():
        return json.loads(lean_path.read_text(encoding="utf-8"))
    try:
        from fybud_actions import build_brand_recommendations

        seed = {
            "id": man.get("brand_id"),
            "name": man.get("brand_name"),
            "currency": "USD",
            "channels": man.get("channels") or [],
            "primary_pain": "",
            "constraint": "",
            "seeded_problem_family": "stock availability",
            "sku_count_seed": 50,
        }
        brands_json = REPO / "lab" / "brands.json"
        if brands_json.exists():
            for b in json.loads(brands_json.read_text(encoding="utf-8")):
                if b.get("id") == seed["id"]:
                    seed.update(b)
                    break
        return build_brand_recommendations(seed, data, max_cards=3)
    except Exception as exc:  # noqa: BLE001
        st.warning(f"Could not build recommendations: {exc}")
        return None


def show_dataframe(df: pd.DataFrame, ui: dict):
    # Newer Streamlit rejects height=None; omit the kwarg for default sizing.
    kwargs = dict(use_container_width=True, hide_index=True)
    if ui.get("compact_tables"):
        kwargs["height"] = 280
    st.dataframe(df, **kwargs)


def render_brand_hub(*, configure_page: bool = True, show_title: bool = True) -> None:
    """Renderable from standalone `streamlit run` or the Lab webapp."""
    if configure_page:
        st.set_page_config(page_title="FyBud Brand Fill-Rate Hub", layout="wide")
    pinned = brand_dir_from_env()
    if show_title:
        st.title("FyBud — Brand Fill-Rate Hub")
        if pinned is None:
            st.caption("One app for all brands. Switch with the dropdown. Synthetic data only.")
        else:
            st.caption("Synthetic data for this brand only.")
    if pinned is not None:
        if not pinned.is_dir():
            st.error(f"BRAND_DIR is not a folder: {pinned}")
            st.stop()
        brand = _brand_record(pinned, _manifest_for(pinned))
        brands = [brand]
    else:
        brands = list_brands()
        if not brands:
            st.error(
                "No brand manifests found under brands/. "
                "Run consultant + generate_brand_apps first."
            )
            st.stop()
        by_label = {b["label"]: b for b in brands}
        choice = st.sidebar.selectbox("Brand", list(by_label.keys()))
        brand = by_label[choice]
    man = brand["manifest"]
    brand_dir: Path = brand["path"]
    data = resolve_data_dir(brand_dir)
    ui = load_ui_config(brand_dir)

    st.sidebar.markdown("---")
    st.sidebar.write(f"**{man.get('brand_name')}**")
    st.sidebar.write(f"{man.get('country')} · {man.get('industry')}")
    st.sidebar.write(f"Tier **{man.get('tier')}** · score {man.get('score', '—')}")
    st.sidebar.write(man.get("arr_band_label", ""))
    st.sidebar.write("Channels:", ", ".join(man.get("channels", [])))
    st.sidebar.write("Modules:", ", ".join(man.get("enabled_modules", [])))
    st.sidebar.markdown("---")
    st.sidebar.caption("UI config (from Phase C feedback)")
    st.sidebar.write("Landing:", ui.get("landing_tab"))
    if pinned is None:
        st.sidebar.caption(f"{len(brands)} brands loaded from `brands/`")
    else:
        st.sidebar.caption("Showing this brand only (BRAND_DIR).")

    st.header(f"{man.get('brand_name')} — Fill Rate Lab")
    st.caption(
        f"{man.get('region')} · {man.get('industry')} · Tier {man.get('tier')} · "
        f"{man.get('arr_band_label', '')}"
    )
    if ui.get("applied_adjustments"):
        last = ui["applied_adjustments"][-1]
        st.info("UI adjusted from brand feedback: " + "; ".join(last.get("changes") or []))

    overview = data / "RCA_Channel_Overview.csv"
    monthly = data / "Monthly_Channel_KPIs.csv"
    po_sum = data / "RCA_Trade_PO_Summary.csv"
    causes = data / "RCA_Trade_Causes.csv"
    po_lines = data / "Trade_PO_Lines.csv"

    if overview.exists() and overview.stat().st_size:
        df = pd.read_csv(overview)
        c1, c2, c3 = st.columns(3)
        c1.metric("Channels", len(df))
        c2.metric("Avg accepted fill %", f"{df['accepted_fill_pct'].mean():.1f}")
        c3.metric("Avg on-time unit fill %", f"{df['on_time_unit_fill_pct'].mean():.1f}")
        st.subheader("Channel fill vs on-time (unit-based)")
        show_dataframe(df, ui)
        st.bar_chart(df.set_index("channel")[["accepted_fill_pct", "on_time_unit_fill_pct"]])
    else:
        st.warning("No channel overview for this brand yet.")

    tab_order = [t for t in (ui.get("tab_order") or DEFAULT_TAB_ORDER) if t in DEFAULT_TAB_ORDER]
    for t in DEFAULT_TAB_ORDER:
        if t not in tab_order:
            tab_order.append(t)
    tabs = st.tabs(tab_order)
    tab_map = dict(zip(tab_order, tabs))


    def render_monthly():
        if monthly.exists() and monthly.stat().st_size:
            show_dataframe(pd.read_csv(monthly), ui)
        else:
            st.info("No monthly KPIs.")


    def render_po_sum():
        if po_sum.exists() and po_sum.stat().st_size:
            show_dataframe(pd.read_csv(po_sum), ui)
        else:
            st.info("No trade PO summary (may be consumer-heavy for this brand).")


    def render_po_lines():
        if po_lines.exists() and po_lines.stat().st_size:
            df = pd.read_csv(po_lines)
            if ui.get("causes_sku_search") and "sku_id" in df.columns:
                q = st.text_input("SKU search", key=f"sku_po_{man.get('brand_id')}")
                if q:
                    df = df[df["sku_id"].astype(str).str.contains(q, case=False, na=False)]
            show_dataframe(df, ui)
        else:
            st.info("No PO line waterfall table.")


    def render_causes():
        if causes.exists() and causes.stat().st_size:
            df = pd.read_csv(causes)
            # Join channel from PO lines when filter enabled
            if ui.get("causes_channel_filter") and po_lines.exists():
                lines = pd.read_csv(po_lines)
                if "po_line_id" in df.columns and "po_line_id" in lines.columns and "channel" in lines.columns:
                    df = df.merge(
                        lines[["po_line_id", "channel", "sku_id"]].drop_duplicates("po_line_id"),
                        on="po_line_id",
                        how="left",
                    )
                chans = sorted({c for c in df.get("channel", pd.Series(dtype=str)).dropna().astype(str)})
                pick = st.multiselect("Channel filter", chans, default=chans, key=f"ch_{man.get('brand_id')}")
                if pick and "channel" in df.columns:
                    df = df[df["channel"].astype(str).isin(pick)]
            if ui.get("causes_confidence_filter") and "confidence" in df.columns:
                levels = sorted({str(x) for x in df["confidence"].dropna()})
                pick_c = st.multiselect(
                    "Confidence filter", levels, default=levels, key=f"conf_{man.get('brand_id')}"
                )
                if pick_c:
                    df = df[df["confidence"].astype(str).isin(pick_c)]
            if ui.get("causes_sku_search"):
                sku_col = "sku_id" if "sku_id" in df.columns else None
                if sku_col:
                    q = st.text_input("SKU search", key=f"sku_causes_{man.get('brand_id')}")
                    if q:
                        df = df[df[sku_col].astype(str).str.contains(q, case=False, na=False)]
            show_dataframe(df, ui)
        else:
            st.info("No RCA cause rows.")


    def render_recommendations():
        st.caption("Lean Action Engine — read-only recommendation cards (no tickets / writebacks).")
        payload = load_lean_payload(brand_dir, man, data)
        if not payload:
            st.info("No recommendation cards yet.")
            return
        if ui.get("export_recommendations_csv"):
            rows = []
            for rec in payload.get("recommendations") or []:
                rows.append(
                    {
                        "recommendation_id": rec.get("recommendation_id"),
                        "cause": (rec.get("cause") or {}).get("code"),
                        "channel": rec.get("channel"),
                        "sku": rec.get("sku"),
                        "owner": (rec.get("owner") or {}).get("role"),
                        "playbook": (rec.get("action") or {}).get("playbook_id"),
                        "priority": (rec.get("priority") or {}).get("score"),
                        "instruction": (rec.get("action") or {}).get("instruction"),
                    }
                )
            if rows:
                csv = pd.DataFrame(rows).to_csv(index=False)
                st.download_button(
                    "Export recommendations CSV",
                    data=csv,
                    file_name=f"{man.get('brand_id')}_recommendations.csv",
                    mime="text/csv",
                )
        for i, rec in enumerate(payload.get("recommendations") or [], start=1):
            owner = rec.get("owner") or {}
            action = rec.get("action") or {}
            pri = rec.get("priority") or {}
            impact = rec.get("expected_impact") or {}
            with st.container(border=True):
                badge = ""
                if ui.get("show_owner_needs_review_badge") and owner.get("needs_review"):
                    badge = " · owner needs_review"
                st.markdown(
                    f"**Card {i} · {str(pri.get('band', '')).upper()} priority "
                    f"({pri.get('score')}/100){badge}**"
                )
                st.write(
                    f"Cause `{((rec.get('cause') or {}).get('code'))}` · "
                    f"{rec.get('channel')} / {rec.get('sku')}"
                )
                st.write(f"**Owner:** {owner.get('role')} (needs_review={owner.get('needs_review')})")
                st.write(f"**Action [{action.get('playbook_id')}]:** {action.get('instruction')}")
                st.write(
                    f"Prerequisites: {action.get('prerequisites')} · "
                    f"Impact at risk: {impact.get('value')} {impact.get('type')}"
                )
                if ui.get("highlight_data_gaps") and rec.get("data_gaps"):
                    st.warning("Data gaps: " + ", ".join(map(str, rec.get("data_gaps") or [])))
                else:
                    st.caption(
                        f"Data gaps: {rec.get('data_gaps')} · Evidence: {rec.get('evidence_refs')} · "
                        f"Mode: {action.get('execution_mode')}"
                    )
                if ui.get("show_priority_component_breakdown"):
                    comps = (pri.get("components") or {})
                    if comps:
                        st.write("Priority components:", comps)
                if ui.get("rec_card_expand_rationale"):
                    with st.expander("Priority rationale"):
                        st.write(
                            {
                                "rationale": pri.get("rationale"),
                                "weights": pri.get("weights"),
                                "scoring_version": pri.get("scoring_version"),
                            }
                        )
        with st.expander("Requirement trace (Phase B → demo)"):
            st.json(payload.get("requirement_trace") or [])


    def render_outcomes():
        if ui.get("outcomes_noncausal_banner"):
            st.warning(
                "Observational outcomes only — not ticket closure, not claimed causal ROI / uplift."
            )
        else:
            st.caption("Observational outcomes only — not ticket closure, not claimed causal ROI.")
        payload = load_lean_payload(brand_dir, man, data)
        if not payload:
            st.info("Generate recommendations (Phase C / Lean Action Engine) to see outcomes.")
            return
        for rec in payload.get("recommendations") or []:
            out = rec.get("outcome") or {}
            st.markdown(f"**{rec.get('recommendation_id')}** — status: `{out.get('status')}`")
            st.write(out.get("limitation") or out.get("reason") or "")
            svc = out.get("service_observation") or {}
            if svc:
                st.write(
                    f"Baseline channel {svc.get('channel')}: "
                    f"accepted {svc.get('accepted_fill_pct')}% / "
                    f"on-time {svc.get('on_time_unit_fill_pct')}%"
                )
            st.divider()


    def render_profile():
        prof = brand_dir / "operating_profile.json"
        if not prof.exists():
            st.info("No operating profile JSON.")
            return
        data_json = json.loads(prof.read_text(encoding="utf-8"))
        if ui.get("hide_dense_profile_by_default"):
            with st.expander("Operating profile JSON", expanded=False):
                st.json(data_json)
        else:
            st.json(data_json)


    renderers = {
        "Monthly KPIs": render_monthly,
        "Trade PO RCA": render_po_sum,
        "PO lines / waterfall": render_po_lines,
        "Causes": render_causes,
        "Recommendations": render_recommendations,
        "Outcomes": render_outcomes,
        "Profile": render_profile,
        "Manifest": lambda: st.json({"manifest": man, "ui_config": ui}),
    }

    for name, tab in tab_map.items():
        with tab:
            renderers[name]()

    st.caption(
        "Synthetic fictional brands. Accepted fill ≠ OTIF. "
        "Lean Action Engine is read-only. UI config comes from Phase C feedback (max 2 iters, UI-only)."
    )


if __name__ == "__main__":
    render_brand_hub(configure_page=True)
