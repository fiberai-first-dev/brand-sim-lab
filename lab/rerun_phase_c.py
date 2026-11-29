"""Re-run Phase C only against a prior A/B experiment, with Lean Action Engine + UI journey.

Uses existing profiles, brand_reviews, and brand synthetic data from --from-run.
Does not re-interview brands (Phase A/B).

Usage:
  python rerun_phase_c.py --from-run runs/20261108_120930_live_30brands --mode dry-run --brands 2
  python rerun_phase_c.py --from-run runs/20261108_120930_live_30brands --mode live --brands 30 --budget-usd 20
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from personas import attach_personas
from run_experiment import live_call, load_brands, write_json, dump_event
from satisfaction_loop import run_phase_c

ROOT = Path(__file__).resolve().parent
BRANDS_ROOT = ROOT.parent / "brands"


def fingerprint_from_data(data_dir: Path) -> str:
    overview = data_dir / "RCA_Channel_Overview.csv"
    if not overview.exists() or not overview.stat().st_size:
        return "no channel overview"
    import pandas as pd

    df = pd.read_csv(overview)
    parts = []
    for _, r in df.iterrows():
        parts.append(
            f"{r.get('channel')}: accepted {r.get('accepted_fill_pct')}% / "
            f"on-time {r.get('on_time_unit_fill_pct')}%"
        )
    return "; ".join(parts)


def main():
    # override=True so lab/.env wins over a stale OPENAI_API_KEY in the shell
    load_dotenv(ROOT / ".env", override=True)
    p = argparse.ArgumentParser(description="Phase C re-eval with Lean Action Engine + UI journey")
    p.add_argument("--from-run", required=True, help="Prior run dir with brand_reviews.json")
    p.add_argument("--mode", choices=["dry-run", "live"], default="dry-run")
    p.add_argument("--brands", type=int, default=30)
    p.add_argument("--only", help="Single brand id e.g. B24")
    p.add_argument("--satisfaction-iters", type=int, default=2)
    p.add_argument("--pass-score", type=int, default=4)
    p.add_argument("--budget-usd", type=float, default=20.0)
    p.add_argument("--fybud-model", default=None)
    p.add_argument("--brand-model", default=None)
    args = p.parse_args()

    from_run = Path(args.from_run)
    if not from_run.is_absolute():
        from_run = ROOT / from_run
    reviews = json.loads((from_run / "brand_reviews.json").read_text(encoding="utf-8"))
    reviews_by_id = {r["brand_id"]: r for r in reviews}

    # Copied later into new run so lab/dashboard Conversations/Overview work

    brands = load_brands()
    if args.only:
        brands = [b for b in brands if b["id"] == args.only]
    else:
        brands = brands[: args.brands]

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    run_dir = ROOT / "runs" / f"{stamp}_{args.mode}_phaseC_lean_action_{len(brands)}brands"
    for sub in ("satisfaction", "ui_journeys", "lean_actions", "transcripts", "profiles", "recommendation_logs"):
        (run_dir / sub).mkdir(parents=True, exist_ok=True)

    brand_model = args.brand_model or os.getenv("BRAND_MODEL", "gpt-4o-mini")
    fybud_model = args.fybud_model or os.getenv("FYBUD_MODEL", "gpt-5-mini")
    meter = {"usd": 0.0, "calls": 0, "tokens_in": 0, "tokens_out": 0}
    client = None
    if args.mode == "live":
        from openai import OpenAI

        client = OpenAI()

    config = {
        "mode": args.mode,
        "phases": ["C_product_satisfaction_lean_action", "C_ui_journey"],
        "from_run": str(from_run),
        "solution_extension": "Lean Owner & Action Recommendation Engine v1",
        "satisfaction_iters": args.satisfaction_iters,
        "pass_score": args.pass_score,
        "brand_ids": [b["id"] for b in brands],
        "brand_model": brand_model,
        "fybud_model": fybud_model,
        "estimated_budget_usd": args.budget_usd,
        "created_utc": stamp,
        "state": "running",
        "note": (
            "Phase C-only re-eval. Reuses Phase A/B evidence from from_run. "
            "Adds Lean Action Engine demo + Streamlit UI journey simulation."
        ),
    }
    write_json(run_dir / "experiment.json", config)
    # So dashboard Conversations/Overview can show prior discovery context
    write_json(run_dir / "brand_reviews.json", reviews)
    for optional in ("product_backlog.json", "brand_data_paths.json", "brand_priority.json"):
        src = from_run / optional
        if src.exists():
            write_json(run_dir / optional, json.loads(src.read_text(encoding="utf-8")))

    satisfactions = []
    try:
        for brand in brands:
            print(f"\n=== {brand['id']} {brand['name']} — Phase C lean action re-eval ===")
            review = reviews_by_id.get(brand["id"])
            if not review:
                print("  skip — no prior review")
                continue
            data_dir = Path(review.get("data_dir") or (BRANDS_ROOT / f"{brand['id']}_{brand['name']}" / "data"))
            profile_path = from_run / "profiles" / f"{brand['id']}_operating_profile.json"
            if not profile_path.exists():
                profile_path = BRANDS_ROOT / f"{brand['id']}_{brand['name']}" / "operating_profile.json"
            profile_dump = (
                json.loads(profile_path.read_text(encoding="utf-8")) if profile_path.exists() else {}
            )
            # copy profile into new run for convenience
            if profile_dump:
                write_json(run_dir / "profiles" / f"{brand['id']}_operating_profile.json", profile_dump)
            fp = fingerprint_from_data(data_dir)

            sat = run_phase_c(
                mode=args.mode,
                brand=brand,
                review=review,
                fingerprint=fp,
                profile_dump=profile_dump,
                client=client,
                brand_model=brand_model,
                fybud_model=fybud_model,
                live_call=live_call,
                meter=meter,
                cap=args.budget_usd,
                max_iters=args.satisfaction_iters,
                pass_score=args.pass_score,
                brands_root=BRANDS_ROOT,
                dump_event=dump_event,
                run_dir=run_dir,
                data_dir=data_dir,
            )
            satisfactions.append(sat)
            write_json(run_dir / "satisfaction" / f"{brand['id']}_satisfaction.json", sat)

            transcript = (
                f"# {brand['name']} — Phase C Lean Action Engine + UI re-eval\n\n"
                f"From prior run: `{from_run.name}`\n\n"
                f"KPI fingerprint: {fp}\n\n"
                f"Final satisfied: {sat.get('final_satisfied')} | score={sat.get('final_score')} | "
                f"action={sat.get('final_action_engine_score')} | ui={sat.get('final_ui_score')} | "
                f"iters={sat.get('iterations')}\n\n"
                f"## Phase C messages\n\n"
            )
            for m in sat.get("messages") or []:
                transcript += f"### {m.get('phase', 'C')}{m.get('round')} — {m['speaker']}\n\n{m['text']}\n\n"
            ui = sat.get("ui_journey") or {}
            transcript += (
                "## UI journey structured\n\n"
                f"```json\n{json.dumps(ui, indent=2, ensure_ascii=False)}\n```\n"
            )
            (run_dir / "transcripts" / f"{brand['id']}_{brand['name']}.md").write_text(
                transcript, encoding="utf-8"
            )

            # checkpoint aggregates
            write_json(run_dir / "satisfaction_results.json", satisfactions)
            write_json(run_dir / "ui_journey_results.json", [s.get("ui_journey") for s in satisfactions])
            write_json(run_dir / "usage.json", meter)

        config["state"] = "completed"
    except (KeyboardInterrupt, Exception) as exc:
        config["state"] = "interrupted"
        config["error"] = str(exc)
        write_json(run_dir / "experiment.json", config)
        write_json(run_dir / "satisfaction_results.json", satisfactions)
        write_json(run_dir / "usage.json", meter)
        if isinstance(exc, KeyboardInterrupt):
            print("\nInterrupted. Partial run saved.")
            return run_dir
        raise

    write_json(run_dir / "experiment.json", config)
    passed_n = sum(1 for s in satisfactions if s.get("final_satisfied"))
    n = len(satisfactions) or 1
    avg_sat = sum(s.get("final_score") or 0 for s in satisfactions) / n
    avg_ui = sum(s.get("final_ui_score") or 0 for s in satisfactions) / n
    avg_ae = sum(s.get("final_action_engine_score") or 0 for s in satisfactions) / n
    report = (
        f"# FyBud Phase C re-eval — Lean Action Engine — {args.mode}\n\n"
        f"From: `{from_run}`\n\n"
        f"Brands: {len(satisfactions)} | max iters: {args.satisfaction_iters} | "
        f"pass score: {args.pass_score}\n\n"
        f"Estimated API spend: ${meter['usd']:.4f}\n\n"
        f"## Outcomes\n\n"
        f"Passed: **{passed_n}/{len(satisfactions)}** | "
        f"Mean satisfaction: **{avg_sat:.2f}/5** | "
        f"Mean action-engine: **{avg_ae:.2f}/5** | "
        f"Mean UI: **{avg_ui:.2f}/5**\n\n"
        f"## Per-brand\n\n"
    )
    for s in satisfactions:
        ui = s.get("ui_journey") or {}
        report += (
            f"- {s['brand_id']} {s['brand_name']}: sat={s.get('final_score')} "
            f"action={s.get('final_action_engine_score')} ui={s.get('final_ui_score')} "
            f"passed={s.get('final_satisfied')} iters={s.get('iterations')} "
            f"weekly_ui={ui.get('would_use_weekly')}\n"
        )
    report += "\n## UI journey highlights\n\n"
    for s in satisfactions:
        ui = s.get("ui_journey") or {}
        report += (
            f"### {s['brand_id']} {s['brand_name']}\n"
            f"- Journey: {' → '.join(ui.get('journey_steps') or [])}\n"
            f"- Liked: {ui.get('liked')}\n"
            f"- Friction: {ui.get('friction')}\n"
            f"- Rec panel: {ui.get('recommendation_panel_take')}\n"
            f"- Summary: {ui.get('sentiment_summary')}\n\n"
        )
    (run_dir / "report.md").write_text(report, encoding="utf-8")
    print(f"\nDONE: {run_dir}")
    print(f"API calls: {meter['calls']} | USD ${meter['usd']:.4f}")
    print(f"Passed {passed_n}/{len(satisfactions)} | sat {avg_sat:.2f} | action {avg_ae:.2f} | ui {avg_ui:.2f}")
    return run_dir


if __name__ == "__main__":
    main()
