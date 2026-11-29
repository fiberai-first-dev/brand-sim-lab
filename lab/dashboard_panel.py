"""Shared Results dashboard panel (used by dashboard.py and Lab webapp)."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent


def render_dashboard(*, configure_page: bool = True) -> None:
    if configure_page:
        st.set_page_config(page_title="FyBud AI Lab", layout="wide")
    st.title("FyBud AI Lab — Results")
    st.caption(
        "Growth-stage D2C brand agents · Operating profiles · Brand-owned synthetic data · "
        "Product discovery · Shared fill-rate kit"
    )
    runs = sorted((ROOT / "runs").glob("*/experiment.json"), reverse=True)
    if not runs:
        st.info(
            "No runs found. Launch an experiment from the **Run experiment** page, or CLI:\n\n"
            "`python run_experiment.py --mode dry-run --brands 3 --profile-rounds 4 --rounds 4 --dual-brand-agents`"
        )
        return
    selected = st.sidebar.selectbox("Experiment run", runs, format_func=lambda p: p.parent.name)
    folder = selected.parent

    def load(name, default):
        f = folder / name
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else default

    config = load("experiment.json", {})
    reviews = load("brand_reviews.json", [])
    backlog = load("product_backlog.json", [])
    results = load("inventory_results.json", [])
    usage = load("usage.json", {})
    data_paths = load("brand_data_paths.json", [])
    priority = load("brand_priority.json", {})
    satisfactions = load("satisfaction_results.json", [])

    tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs(
        [
            "Overview",
            "Conversations",
            "Profiles & data",
            "Product roadmap",
            "Satisfaction",
            "Priority / tiers",
            "Inventory toy",
        ]
    )

    transcript_files = (
        sorted((folder / "transcripts").glob("*.md")) if (folder / "transcripts").exists() else []
    )
    session_brands = []
    if reviews:
        session_brands = [
            {"brand_id": r["brand_id"], "brand_name": r["brand_name"], "source": "review", "row": r}
            for r in reviews
        ]
    elif satisfactions:
        session_brands = [
            {
                "brand_id": s["brand_id"],
                "brand_name": s["brand_name"],
                "source": "satisfaction",
                "row": s,
            }
            for s in satisfactions
        ]
    elif transcript_files:
        for tf in transcript_files:
            parts = tf.stem.split("_", 1)
            session_brands.append(
                {
                    "brand_id": parts[0],
                    "brand_name": parts[1] if len(parts) > 1 else parts[0],
                    "source": "transcript",
                    "row": {"path": str(tf)},
                }
            )

    with tab1:
        a, b, c, d = st.columns(4)
        a.metric("Completed brand sessions", len(session_brands) or len(reviews))
        b.metric("Phase B rounds", config.get("rounds_phase_b", config.get("rounds_per_brand", "—")))
        c.metric("Product capabilities", len(backlog) if isinstance(backlog, list) else len(backlog or {}))
        spend = usage.get("estimated_cost_usd", usage.get("usd", 0)) or 0
        d.metric("Approx. API spend", f"${spend:.4f}")
        st.write("Run status:", config.get("state", "unknown"))
        st.write("Phases:", ", ".join(config.get("phases", [])))
        if config.get("from_run"):
            st.caption(f"Phase C re-eval from prior run: `{config.get('from_run')}`")
        st.warning(
            "All brands and dialogue are synthetic. CrunchCo under lab/data/crunchco_reference is "
            "schema reference only — each brand has its own generated dataset."
        )
        if reviews:
            df = pd.DataFrame(
                [
                    {
                        "Brand": r["brand_name"],
                        "ARR band": r.get("arr_band_label", ""),
                        "Summary": r.get("customer_summary", ""),
                        "Features": ", ".join(f["feature"] for f in r.get("features", [])),
                        "Data": r.get("data_dir", ""),
                    }
                    for r in reviews
                ]
            )
            st.dataframe(df, use_container_width=True, hide_index=True)
        elif satisfactions:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Brand": s.get("brand_name"),
                            "Country": s.get("country"),
                            "Sat": s.get("final_score"),
                            "Action": s.get("final_action_engine_score"),
                            "UI": s.get("final_ui_score"),
                            "Passed": s.get("final_satisfied"),
                            "Iters": s.get("iterations"),
                        }
                        for s in satisfactions
                    ]
                ),
                use_container_width=True,
                hide_index=True,
            )

    with tab2:
        if not session_brands:
            st.info(
                "No brand sessions yet. For Phase C-only runs, ensure `transcripts/` or "
                "`satisfaction_results.json` exist in the selected run folder."
            )
        else:
            options = {b["brand_id"]: b["brand_name"] for b in session_brands}
            brand_id = st.selectbox("Brand", list(options), format_func=lambda x: f"{x} — {options[x]}")
            entry = next(b for b in session_brands if b["brand_id"] == brand_id)
            if entry["source"] == "review":
                review = entry["row"]
                st.subheader("Customer summary")
                st.write(review.get("customer_summary", ""))
                st.write("Objections:", review.get("objections", []))
            elif entry["source"] == "satisfaction":
                s = entry["row"]
                st.subheader("Phase C outcome")
                st.write(
                    f"Score {s.get('final_score')}/5 · Action {s.get('final_action_engine_score')} · "
                    f"UI {s.get('final_ui_score')} · Passed={s.get('final_satisfied')} · "
                    f"Iters={s.get('iterations')}"
                )
                st.caption(s.get("solution_extension") or "")
            brand_files = list((folder / "transcripts").glob(f"{brand_id}_*.md"))
            if brand_files:
                st.markdown(brand_files[0].read_text(encoding="utf-8"))
            else:
                st.info("No transcript markdown for this brand in this run.")

    with tab3:
        st.write("Brand-owned synthetic datasets (not CrunchCo copies)")
        if data_paths:
            st.dataframe(pd.DataFrame(data_paths), use_container_width=True, hide_index=True)
        profiles = (
            sorted((folder / "profiles").glob("*_operating_profile.json"))
            if (folder / "profiles").exists()
            else []
        )
        if profiles:
            choice = st.selectbox("Operating profile", profiles, format_func=lambda p: p.stem)
            st.json(json.loads(choice.read_text(encoding="utf-8")))
        else:
            st.info("No profiles yet.")

    with tab4:
        if backlog:
            df = pd.DataFrame(
                [
                    {
                        "Feature": x["feature"],
                        "Distinct brand sessions": len(x["brand_ids"]),
                        "Status": x["status"],
                        "First brand": x["first_seen_brand"],
                    }
                    for x in backlog
                ]
            )
            st.dataframe(df, hide_index=True, use_container_width=True)
            st.bar_chart(df.set_index("Feature")["Distinct brand sessions"])
        else:
            st.info("No product hypotheses collected yet.")
        versions = (
            sorted((folder / "product_versions").glob("*.json"))
            if (folder / "product_versions").exists()
            else []
        )
        if versions:
            choice = st.selectbox("Backlog snapshot", versions, format_func=lambda p: p.stem)
            st.json(json.loads(choice.read_text(encoding="utf-8")))

    with tab5:
        if satisfactions:
            passed = sum(1 for s in satisfactions if s.get("final_satisfied"))
            st.metric("Passed pilot bar", f"{passed}/{len(satisfactions)}")
            df = pd.DataFrame(
                [
                    {
                        "Brand": s.get("brand_name"),
                        "Country": s.get("country"),
                        "Score": s.get("final_score"),
                        "Passed": s.get("final_satisfied"),
                        "Iters": s.get("iterations"),
                        "Modules": ", ".join(s.get("final_modules") or []),
                        "Persona": (s.get("persona_vibe") or "")[:80],
                    }
                    for s in satisfactions
                ]
            )
            st.dataframe(df, use_container_width=True, hide_index=True)
            pick = st.selectbox(
                "Satisfaction detail",
                satisfactions,
                format_func=lambda s: f"{s.get('brand_id')} — {s.get('brand_name')} ({s.get('final_score')}/5)",
            )
            st.json(pick)
        else:
            st.info("No Phase C satisfaction results in this run.")

    with tab6:
        queue = priority.get("build_queue") or []
        if queue:
            st.dataframe(pd.DataFrame(queue), use_container_width=True, hide_index=True)
            st.caption(priority.get("note", ""))
        else:
            st.info("Run `python consultant.py --run-dir <this run folder>` to score tiers.")

    with tab7:
        st.warning(
            "Toy model only: periodic vs daily inventory reviews. Not OTIF / appointment / profit proof."
        )
        if results:
            df = pd.DataFrame(results)
            cols = [
                "brand",
                "baseline_fill_pct",
                "proposed_fill_pct",
                "delta_pp",
                "baseline_avg_stock",
                "proposed_avg_stock",
                "baseline_purchase_orders",
                "proposed_purchase_orders",
            ]
            st.dataframe(df[[c for c in cols if c in df.columns]], hide_index=True, use_container_width=True)
        else:
            st.info("No simulation results yet.")
