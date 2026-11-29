"""FyBud AI Lab — multi-phase multi-brand experiment.

Phase A: Brand agents provide operating profile (channels, fill rates, geography, ARR).
Phase B: Product discovery negotiation with FyBud (shared backlog evolves).
Phase C: Demo built product → brand satisfaction feedback → iterate modules until pass/fail.
Brand agents use country-local communication personas.

Usage:
  python run_experiment.py --mode dry-run --brands 3 --rounds 4 --dual-brand-agents
  python run_experiment.py --mode live --brands 2 --rounds 6 --dual-brand-agents --budget-usd 3
"""
from __future__ import annotations

import argparse
import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from personas import attach_personas, persona_prompt_block
from profile_schema import OperatingProfile, profile_from_brand_seed
from satisfaction_loop import run_phase_c
from sim_engine import simulate_inventory
from synthetic_generator import generate_brand_dataset

ROOT = Path(__file__).resolve().parent
BRANDS_ROOT = ROOT.parent / "brands"

KNOWN_FEATURES = [
    "SKU-level stockout RCA",
    "Automated reorder alerts",
    "Cross-channel inventory allocation",
    "Retail PO commercial validation",
    "Receiving appointment tracking",
    "Warehouse picking exception detection",
    "Expiry-aware replenishment",
    "Stock transfer delay monitoring",
    "OTIF service dashboard",
    "Supplier lead-time monitoring",
    "Demand variability alerts",
]

MODEL_RATES = {
    "gpt-6-luna": (0.10, 0.50),
    "gpt-6.1-sol": (2.00, 10.00),
    "gpt-6.1-terra": (1.00, 5.00),
    "gpt-6-astra": (10.00, 50.00),
    "gpt-5-mini": (0.25, 2.00),
    "gpt-5": (1.25, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
}


def load_brands():
    brands = json.loads((ROOT / "brands.json").read_text(encoding="utf-8"))
    return attach_personas(brands)


def brand_character_instructions(brand: dict, role: str) -> str:
    return (
        f"You are the {role} of {brand['name']}, a FICTIONAL growth-stage {brand['industry']} "
        f"brand in {brand['country']} ({brand.get('arr_band_label', '')}).\n"
        f"{persona_prompt_block(brand)}\n"
        f"Main operational problem: {brand['primary_pain']}. Constraint: {brand['constraint']}. "
        f"Negotiation concern: {brand['hidden_tradeoff']}."
    )


def write_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def dump_event(path: Path, event: dict):
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")


def text_history(messages: list[dict], take=16):
    return "\n".join(f"{m['speaker']}: {m['text']}" for m in messages[-take:])


def compress_backlog(backlog: dict):
    top = sorted(backlog.values(), key=lambda x: (-len(x["brand_ids"]), x["feature"]))[:9]
    return [
        {"feature": x["feature"], "brands_requesting": len(x["brand_ids"]), "status": x["status"]}
        for x in top
    ]


def phrase_for(brand: dict):
    mapping = {
        "stock availability": "SKU-level stockout RCA",
        "allocation": "Cross-channel inventory allocation",
        "supplier delays": "Supplier lead-time monitoring",
        "appointments": "Receiving appointment tracking",
        "master-data validation": "Retail PO commercial validation",
        "picking": "Warehouse picking exception detection",
        "expiry planning": "Expiry-aware replenishment",
        "variant allocation": "Cross-channel inventory allocation",
    }
    return mapping.get(brand.get("seeded_problem_family", ""), "SKU-level stockout RCA")


def _supports_reasoning(model: str) -> bool:
    m = model.lower()
    return any(x in m for x in ("gpt-5", "gpt-6", "o1", "o3", "o4"))


def live_call(client, *, model, instructions, input_text, max_output, meter, cap):
    if meter["usd"] >= cap:
        raise RuntimeError(f"Budget cap ${cap:.2f} reached. Stopping before another API call.")
    kwargs = dict(
        model=model,
        instructions=instructions,
        input=input_text,
        max_output_tokens=max_output,
        store=False,
    )
    if _supports_reasoning(model):
        kwargs["reasoning"] = {"effort": "low"}
    r = client.responses.create(**kwargs)
    used_in = getattr(getattr(r, "usage", None), "input_tokens", 0) or 0
    used_out = getattr(getattr(r, "usage", None), "output_tokens", 0) or 0
    if model not in MODEL_RATES:
        raise ValueError(f"Unknown rates for {model}: add to MODEL_RATES before using")
    ir, orr = MODEL_RATES[model]
    meter["usd"] += (used_in * ir + used_out * orr) / 1_000_000
    meter["calls"] += 1
    meter["tokens_in"] += used_in
    meter["tokens_out"] += used_out
    if not r.output_text.strip():
        raise RuntimeError("Model returned empty output; raise max_output_tokens or lower reasoning effort")
    return r.output_text.strip()


def dry_phase_a_brand(brand, round_num):
    vibe = (brand.get("persona") or {}).get("formality", "professional")
    prompts = [
        f"[{brand['country']} · {vibe}] We operate on {', '.join(brand['channels'])}. Growth stage, {brand.get('arr_band_label', 'mid-growth ARR')}.",
        f"Usual fill is imperfect — main pain is {brand['primary_pain']}. Constraint: {brand['constraint']}.",
        f"We can share channel fill and on-time separately. OTIF is worse than eventual fill on trade channels.",
        f"Warehouses: {brand.get('warehouse_count_seed', 2)}. SKUs roughly {brand.get('sku_count_seed', 36)}. Lead time {brand['lead_time_days']} days.",
    ]
    return prompts[(round_num - 1) % len(prompts)]


def dry_phase_a_fybud(brand, round_num):
    prompts = [
        f"Thanks — confirming {brand['region']} growth-stage brand. Which channels are PO-based vs consumer orders?",
        "Please share usual dispatch fill, accepted fill, and on-time unit fill separately per channel.",
        "Any commercial blocks, appointment misses, or picking gaps you already see in ops?",
        "I'll generate a brand-specific synthetic operating dataset from your profile for RCA — not a copy of another brand.",
    ]
    return prompts[(round_num - 1) % len(prompts)]


def dry_phase_b_brand(brand, round_num, role):
    openings = [
        f"We're seeing {brand['primary_pain']} across {', '.join(brand['channels'])}. Why would we need a new tool?",
        f"Our constraint is {brand['constraint']}. How would you isolate which operational step loses units?",
        f"I worry about: {brand['hidden_tradeoff']} What proof before we adopt?",
        "Which transaction records do you need, and how will you separate fill rate from on-time delivery?",
        "Can we pilot the most relevant capability with one warehouse or channel?",
        "What is the smallest success criterion?",
    ]
    return openings[(round_num - 1) % len(openings)]


def dry_phase_b_fybud(brand, round_num):
    feature = phrase_for(brand)
    phrases = [
        "I would first distinguish requested, allocated, picked, shipped and accepted units by SKU and channel.",
        f"Let's diagnose {feature.lower()} using timestamped evidence; separate eventual fill from timeliness.",
        f"I won't promise uplift yet. Narrow pilot for {feature}, measuring avoidable shortfall and cost.",
        "If evidence is missing, RCA should show unresolved — not invent a root cause.",
        f"Hypothesis: {feature}. Test same transactions before/after an intervention.",
        "Decision gate: lower avoidable shortages without disproportionate stock growth.",
    ]
    return phrases[(round_num - 1) % len(phrases)]


def dry_review(brand, transcript, profile: OperatingProfile):
    return {
        "customer_summary": (
            f"{brand['name']} ({profile.region}, {profile.arr_band_label}) reports {brand['primary_pain']}; "
            f"constraint: {brand['constraint']}."
        ),
        "objections": [brand["hidden_tradeoff"]],
        "success_metric": "Measured reduction in avoidable unfilled units with inventory/ops cost guardrails",
        "pilot_fit": "hypothesis only",
        "features": [
            {
                "feature": phrase_for(brand),
                "customer_evidence": brand["primary_pain"],
                "test_plan": "Use brand-specific synthetic PO/order/SKU evidence in a limited pilot",
            }
        ],
    }


def live_review(client, *, brand, transcript, profile, model, meter, cap):
    from pydantic import BaseModel, Field

    class FeatureIdea(BaseModel):
        feature: str = Field(description="Choose EXACTLY one feature from the allowed list")
        customer_evidence: str
        test_plan: str

    class Review(BaseModel):
        customer_summary: str
        objections: list[str]
        success_metric: str
        pilot_fit: str
        features: list[FeatureIdea]

    if meter["usd"] >= cap:
        raise RuntimeError("Budget cap reached before review")
    allowed = ", ".join(KNOWN_FEATURES)
    parse_kwargs = dict(
        model=model,
        store=False,
        max_output_tokens=2400,
        instructions=(
            "Act as FyBud product research summarizer. Extract only transcript-grounded items. "
            "Separate hypotheses from evidence. Do NOT invent uplift metrics. "
            f"Select 1-3 features with names EXACTLY from: {allowed}."
        ),
        input=(
            f"FICTIONAL COMPANY: {brand['name']}, {brand['industry']}, {brand['country']}, "
            f"ARR band {profile.arr_band_label}\n"
            f"DISCOVERY TRANSCRIPT:\n{text_history(transcript, 24)}"
        ),
        text_format=Review,
    )
    if _supports_reasoning(model):
        parse_kwargs["reasoning"] = {"effort": "low"}
    response = client.responses.parse(**parse_kwargs)
    used_in = getattr(getattr(response, "usage", None), "input_tokens", 0) or 0
    used_out = getattr(getattr(response, "usage", None), "output_tokens", 0) or 0
    ir, orr = MODEL_RATES[model]
    meter["usd"] += (used_in * ir + used_out * orr) / 1e6
    meter["calls"] += 1
    meter["tokens_in"] += used_in
    meter["tokens_out"] += used_out
    result = response.output_parsed
    if result is None:
        raise RuntimeError("Structured review was not returned")
    return result.model_dump()


def live_extract_profile(client, *, brand, transcript, model, meter, cap) -> OperatingProfile:
    """Ask model to fill OperatingProfile; fall back to seed if parse fails lightly."""
    seed = profile_from_brand_seed(brand)
    if meter["usd"] >= cap:
        return seed
    instructions = (
        "Extract an operating profile for this FICTIONAL growth-stage D2C brand from the interview. "
        "Keep channels realistic for the country. Separately report dispatch fill, accepted fill, and on-time unit fill. "
        "Do not invent certified real-world stats beyond the dialogue; if missing, use plausible growth-stage defaults."
    )
    try:
        parse_kwargs = dict(
            model=model,
            store=False,
            max_output_tokens=2000,
            instructions=instructions,
            input=(
                f"SEED PROFILE JSON:\n{seed.model_dump_json()}\n\n"
                f"INTERVIEW TRANSCRIPT:\n{text_history(transcript, 30)}\n"
                "Return an OperatingProfile. Prefer transcript updates over seed when they conflict."
            ),
            text_format=OperatingProfile,
        )
        if _supports_reasoning(model):
            parse_kwargs["reasoning"] = {"effort": "low"}
        response = client.responses.parse(**parse_kwargs)
        used_in = getattr(getattr(response, "usage", None), "input_tokens", 0) or 0
        used_out = getattr(getattr(response, "usage", None), "output_tokens", 0) or 0
        ir, orr = MODEL_RATES[model]
        meter["usd"] += (used_in * ir + used_out * orr) / 1e6
        meter["calls"] += 1
        meter["tokens_in"] += used_in
        meter["tokens_out"] += used_out
        parsed = response.output_parsed
        if parsed is None:
            return seed
        parsed.source = "live-interview"
        parsed.brand_id = brand["id"]
        parsed.brand_name = brand["name"]
        return parsed
    except Exception:
        seed.source = "calibrated-seed"
        return seed


def run(args):
    brands = load_brands()
    if args.only:
        brands = [b for b in brands if b["id"] == args.only.upper()]
        if not brands:
            raise SystemExit(f"Unknown brand {args.only}")
    else:
        brands = brands[: args.brands]

    if args.mode == "live":
        from dotenv import load_dotenv
        from openai import OpenAI

        load_dotenv(ROOT / ".env", override=True)
        key = (os.environ.get("OPENAI_API_KEY", "") or "").strip()
        if not key or key.startswith("replace_") or not key.startswith("sk-"):
            raise SystemExit("Set a valid OPENAI_API_KEY in lab/.env before live mode")
        client = OpenAI(api_key=key, timeout=100, max_retries=2)
    else:
        client = None

    fybud_model = args.fybud_model or os.environ.get("FYBUD_MODEL", "gpt-5-mini")
    brand_model = args.brand_model or os.environ.get("BRAND_MODEL", "gpt-4o-mini")
    if args.mode == "live" and (fybud_model not in MODEL_RATES or brand_model not in MODEL_RATES):
        raise SystemExit("Model needs a known price in MODEL_RATES before starting")

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    run_dir = ROOT / "runs" / f"{timestamp}_{args.mode}_{len(brands)}brands"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "transcripts").mkdir(exist_ok=True)
    (run_dir / "profiles").mkdir(exist_ok=True)
    (run_dir / "product_versions").mkdir(exist_ok=True)

    meter = {"usd": 0.0, "calls": 0, "tokens_in": 0, "tokens_out": 0}
    backlog: dict = {}
    reviews = []
    simulations = []
    data_paths = []
    satisfactions: list[dict] = []

    config = {
        "mode": args.mode,
        "phases": [
            "A_operating_profile",
            "synthetic_data_generation",
            "B_product_discovery",
            "C_product_satisfaction",
        ],
        "rounds_phase_a": args.profile_rounds,
        "rounds_phase_b": args.rounds,
        "satisfaction_iters": args.satisfaction_iters,
        "pass_score": args.pass_score,
        "brand_ids": [b["id"] for b in brands],
        "two_brand_roles": args.dual_brand_agents,
        "brand_model": brand_model,
        "fybud_model": fybud_model,
        "estimated_budget_usd": args.budget_usd,
        "created_utc": timestamp,
        "state": "running",
        "note": (
            "CrunchCo is schema reference only. Brand agents use local country personas. "
            "Phase C demos the product and iterates until satisfaction or max iters."
        ),
    }
    write_json(run_dir / "experiment.json", config)
    (run_dir / "satisfaction").mkdir(exist_ok=True)

    def checkpoint():
        write_json(
            run_dir / "product_backlog.json",
            sorted(backlog.values(), key=lambda x: (-len(x["brand_ids"]), x["feature"])),
        )
        write_json(run_dir / "brand_reviews.json", reviews)
        write_json(
            run_dir / "usage.json",
            {
                **meter,
                "estimated_cost_usd": round(meter["usd"], 5),
                "warning": "Estimates assume uncached input; compare with API billing.",
            },
        )
        write_json(run_dir / "inventory_results.json", simulations)
        write_json(run_dir / "brand_data_paths.json", data_paths)
        write_json(run_dir / "satisfaction_results.json", satisfactions)

    try:
        for idx, brand in enumerate(brands, 1):
            print(f"\n[{idx}/{len(brands)}] {brand['name']} ({brand['country']} / {brand['industry']})")
            messages_a: list[dict] = []
            messages_b: list[dict] = []

            # ----- Phase A -----
            print("  Phase A — operating profile interview")
            for round_num in range(1, args.profile_rounds + 1):
                role = (
                    "Finance Lead"
                    if args.dual_brand_agents and round_num % 3 == 0
                    else "Operations Lead"
                )
                if args.mode == "dry-run":
                    brand_text = dry_phase_a_brand(brand, round_num)
                else:
                    instructions = (
                        brand_character_instructions(brand, role)
                        + " Answer FyBud's data interview: channels, warehouses, SKUs, "
                        "usual dispatch/accepted/on-time fills, pains. Be concrete but synthetic. 2-5 sentences."
                    )
                    brand_text = live_call(
                        client,
                        model=brand_model,
                        instructions=instructions,
                        input_text=(
                            f"Profile interview round {round_num}/{args.profile_rounds}.\n"
                            f"Transcript:\n{text_history(messages_a)}\nReply as {role}."
                        ),
                        max_output=700,
                        meter=meter,
                        cap=args.budget_usd,
                    )
                brand_msg = {
                    "phase": "A",
                    "speaker": f"{brand['name']} — {role}",
                    "text": brand_text,
                    "round": round_num,
                }
                messages_a.append(brand_msg)
                dump_event(run_dir / "events.jsonl", {"brand_id": brand["id"], **brand_msg})

                if args.mode == "dry-run":
                    fy_text = dry_phase_a_fybud(brand, round_num)
                else:
                    fy_text = live_call(
                        client,
                        model=fybud_model,
                        instructions=(
                            "You are FyBud interviewing a fictional D2C brand to build an operating profile "
                            "for synthetic fill-rate RCA data. Ask targeted questions on channels, fill vs OTIF, "
                            "exceptions. Keep 2-5 sentences. Do not claim real customer research."
                        ),
                        input_text=(
                            f"Customer: {brand['name']} ({brand['industry']}, {brand['country']}).\n"
                            f"Transcript:\n{text_history(messages_a)}\nAsk/confirm next profile detail."
                        ),
                        max_output=700,
                        meter=meter,
                        cap=args.budget_usd,
                    )
                fy_msg = {"phase": "A", "speaker": "FyBud", "text": fy_text, "round": round_num}
                messages_a.append(fy_msg)
                dump_event(run_dir / "events.jsonl", {"brand_id": brand["id"], **fy_msg})

            if args.mode == "dry-run":
                profile = profile_from_brand_seed(brand, data_tier="B")
                profile.source = "dry-run-default"
            else:
                profile = live_extract_profile(
                    client,
                    brand=brand,
                    transcript=messages_a,
                    model=fybud_model,
                    meter=meter,
                    cap=args.budget_usd,
                )

            write_json(run_dir / "profiles" / f"{brand['id']}_operating_profile.json", profile.model_dump())

            # ----- Generate brand-specific synthetic data -----
            print("  Generating brand-specific synthetic dataset…")
            data_dir = generate_brand_dataset(profile)
            data_paths.append(
                {
                    "brand_id": brand["id"],
                    "brand_name": brand["name"],
                    "data_dir": str(data_dir),
                    "arr_local": profile.arr_local,
                    "currency": profile.currency,
                    "channels": profile.channels,
                }
            )
            print(f"  Data → {data_dir}")

            # Fingerprint for Phase B grounding
            overview_path = data_dir / "RCA_Channel_Overview.csv"
            fingerprint = ""
            if overview_path.exists() and overview_path.stat().st_size:
                with overview_path.open(encoding="utf-8") as f:
                    rows = list(csv.DictReader(f))
                fingerprint = "; ".join(
                    f"{r['channel']}: accepted {r['accepted_fill_pct']}% / on-time {r['on_time_unit_fill_pct']}%"
                    for r in rows
                )

            # ----- Phase B -----
            print("  Phase B — product discovery")
            shared = compress_backlog(backlog)
            for round_num in range(1, args.rounds + 1):
                role = (
                    "Finance Lead"
                    if args.dual_brand_agents and round_num % 3 == 0
                    else "Operations Lead"
                )
                if args.mode == "dry-run":
                    brand_text = dry_phase_b_brand(brand, round_num, role)
                else:
                    instructions = (
                        brand_character_instructions(brand, role)
                        + " You are a skeptical buyer of FyBud inventory/fill-rate software. "
                        f"Your synthetic KPI fingerprint: {fingerprint}. "
                        "Challenge ROI/integration in your local style. 2-5 sentences."
                    )
                    brand_text = live_call(
                        client,
                        model=brand_model,
                        instructions=instructions,
                        input_text=(
                            f"Discovery round {round_num}/{args.rounds}.\n"
                            f"Transcript:\n{text_history(messages_b)}\nReply as {role}."
                        ),
                        max_output=800,
                        meter=meter,
                        cap=args.budget_usd,
                    )
                brand_msg = {
                    "phase": "B",
                    "speaker": f"{brand['name']} — {role}",
                    "text": brand_text,
                    "round": round_num,
                }
                messages_b.append(brand_msg)
                dump_event(run_dir / "events.jsonl", {"brand_id": brand["id"], **brand_msg})

                if args.mode == "dry-run":
                    fy_text = dry_phase_b_fybud(brand, round_num)
                else:
                    fy_text = live_call(
                        client,
                        model=fybud_model,
                        instructions=(
                            "You are FyBud's product founder. Discover needs before proposing. "
                            "Separate fill rate from OTIF. Propose minimal testable pilots. "
                            "No fabricated uplift. 2-6 sentences.\n"
                            f"Cross-customer hypotheses: {json.dumps(shared, ensure_ascii=False)}\n"
                            f"This brand KPI fingerprint: {fingerprint}"
                        ),
                        input_text=(
                            f"Customer: {brand['name']}. Round {round_num}/{args.rounds}.\n"
                            f"Transcript:\n{text_history(messages_b)}\nRespond."
                        ),
                        max_output=1000,
                        meter=meter,
                        cap=args.budget_usd,
                    )
                fy_msg = {"phase": "B", "speaker": "FyBud", "text": fy_text, "round": round_num}
                messages_b.append(fy_msg)
                dump_event(run_dir / "events.jsonl", {"brand_id": brand["id"], **fy_msg})
                print(f"    Round {round_num}: {role} ↔ FyBud")

            if args.mode == "dry-run":
                review = dry_review(brand, messages_b, profile)
            else:
                review = live_review(
                    client,
                    brand=brand,
                    transcript=messages_b,
                    profile=profile,
                    model=fybud_model,
                    meter=meter,
                    cap=args.budget_usd,
                )
            review["brand_id"] = brand["id"]
            review["brand_name"] = brand["name"]
            review["arr_band_label"] = profile.arr_band_label
            review["data_dir"] = str(data_dir)
            review["persona_vibe"] = (brand.get("persona") or {}).get("locale_vibe")
            reviews.append(review)

            for item in review["features"]:
                feature = item["feature"]
                if feature not in KNOWN_FEATURES:
                    continue
                if feature not in backlog:
                    backlog[feature] = {
                        "feature": feature,
                        "brand_ids": [],
                        "first_seen_brand": brand["id"],
                        "status": "hypothesis",
                        "evidence": [],
                    }
                b = backlog[feature]
                if brand["id"] not in b["brand_ids"]:
                    b["brand_ids"].append(brand["id"])
                b["evidence"].append(
                    {"brand_id": brand["id"], "quote_or_summary": item["customer_evidence"][:400]}
                )
                if len(b["brand_ids"]) >= 3:
                    b["status"] = "priority candidate — requires implementation & testing"

            # ----- Phase C: demo product → satisfaction → iterate -----
            sat = run_phase_c(
                mode=args.mode,
                brand=brand,
                review=review,
                fingerprint=fingerprint,
                profile_dump=profile.model_dump(),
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
            review["satisfaction_final_score"] = sat.get("final_score")
            review["satisfaction_passed"] = sat.get("final_satisfied")
            write_json(run_dir / "satisfaction" / f"{brand['id']}_satisfaction.json", sat)

            sim = simulate_inventory(brand, seed=args.seed)
            simulations.append(sim)

            transcript_md = (
                f"# {brand['name']} — Fictional discovery + satisfaction session\n\n"
                f"Region: {brand['country']} | Industry: {brand['industry']} | "
                f"ARR band: {profile.arr_band_label}\n\n"
                f"Persona: {(brand.get('persona') or {}).get('locale_vibe', '')}\n\n"
                f"Synthetic data: `{data_dir}`\n\n"
                f"KPI fingerprint: {fingerprint}\n\n"
                f"## Phase A — Operating profile interview\n\n"
            )
            for m in messages_a:
                transcript_md += f"### A{m['round']} — {m['speaker']}\n\n{m['text']}\n\n"
            transcript_md += "## Phase B — Product discovery\n\n"
            for m in messages_b:
                transcript_md += f"### B{m['round']} — {m['speaker']}\n\n{m['text']}\n\n"
            transcript_md += (
                f"## Product research review\n\n```json\n{json.dumps(review, indent=2, ensure_ascii=False)}\n```\n\n"
                f"## Phase C — Product demo & satisfaction (Lean Action Engine)\n\n"
                f"Final satisfied: {sat.get('final_satisfied')} | "
                f"Score: {sat.get('final_score')} | ActionEngine: {sat.get('final_action_engine_score')} | "
                f"UI: {sat.get('final_ui_score')} | Iterations: {sat.get('iterations')}\n\n"
            )
            for m in sat.get("messages") or []:
                label = m.get("phase", "C")
                transcript_md += f"### {label}{m['round']} — {m['speaker']}\n\n{m['text']}\n\n"
            ui = sat.get("ui_journey") or {}
            if ui:
                transcript_md += (
                    "## UI journey (Streamlit simulation)\n\n"
                    f"UI score: {ui.get('ui_score')} | Would use weekly: {ui.get('would_use_weekly')}\n\n"
                    f"Journey: {' → '.join(ui.get('journey_steps') or [])}\n\n"
                    f"Liked: {ui.get('liked')}\n\nFriction: {ui.get('friction')}\n\n"
                    f"Missing: {ui.get('missing_ui')}\n\n"
                    f"Recommendation panel take: {ui.get('recommendation_panel_take')}\n\n"
                    f"Summary: {ui.get('sentiment_summary')}\n\n"
                )
            (run_dir / "transcripts" / f"{brand['id']}_{brand['name']}.md").write_text(
                transcript_md, encoding="utf-8"
            )
            write_json(
                run_dir / "product_versions" / f"after_{brand['id']}.json",
                {
                    "after_customer": brand["name"],
                    "backlog": compress_backlog(backlog),
                    "satisfaction": {
                        "passed": sat.get("final_satisfied"),
                        "score": sat.get("final_score"),
                        "modules": sat.get("final_modules"),
                    },
                },
            )
            checkpoint()

        config["state"] = "completed"
    except (KeyboardInterrupt, Exception) as exc:
        config["state"] = "interrupted"
        config["error"] = str(exc)
        write_json(run_dir / "experiment.json", config)
        checkpoint()
        if isinstance(exc, KeyboardInterrupt):
            print("\nInterrupted. Partial run saved.")
        else:
            raise
    else:
        write_json(run_dir / "experiment.json", config)
        with (run_dir / "inventory_results.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(simulations[0]) if simulations else [])
            if simulations:
                writer.writeheader()
                writer.writerows(simulations)
        avg_base = sum(s["baseline_fill_pct"] for s in simulations) / len(simulations) if simulations else 0
        avg_new = sum(s["proposed_fill_pct"] for s in simulations) / len(simulations) if simulations else 0
        passed_n = sum(1 for s in satisfactions if s.get("final_satisfied"))
        avg_sat = (
            sum(s.get("final_score") or 0 for s in satisfactions) / len(satisfactions)
            if satisfactions
            else 0
        )
        avg_ui = (
            sum(s.get("final_ui_score") or 0 for s in satisfactions) / len(satisfactions)
            if satisfactions
            else 0
        )
        avg_ae = (
            sum(s.get("final_action_engine_score") or 0 for s in satisfactions) / len(satisfactions)
            if satisfactions
            else 0
        )
        report = (
            f"# FyBud experiment report — {args.mode}\n\n"
            f"Brands: {len(reviews)} | Phase A rounds: {args.profile_rounds} | "
            f"Phase B rounds: {args.rounds} | Satisfaction iters max: {args.satisfaction_iters}\n\n"
            f"Solution extension: Lean Owner & Action Recommendation Engine\n\n"
            f"Estimated API spend: ${meter['usd']:.4f}\n\n"
            f"## Satisfaction outcomes\n\n"
            f"Passed pilot bar: **{passed_n}/{len(satisfactions)}** | "
            f"Mean final score: **{avg_sat:.2f}/5** | "
            f"Mean action-engine: **{avg_ae:.2f}/5** | Mean UI: **{avg_ui:.2f}/5**\n\n"
            f"## Brand-owned synthetic data\n\n"
            f"Each brand has its own dataset under `brands/<id>_*/data/` "
            f"(CrunchCo under `lab/data/crunchco_reference/` is schema reference only).\n\n"
            f"## Toy replenishment experiment (independent)\n\n"
            f"Baseline fill: {avg_base:.2f}% → daily-review: {avg_new:.2f}% "
            f"(not proof of product uplift).\n\n"
            f"## Cross-customer candidate capabilities\n\n"
        )
        for b in sorted(backlog.values(), key=lambda v: -len(v["brand_ids"])):
            report += (
                f"- {b['feature']}: {len(b['brand_ids'])} brand sessions; {b['status']}\n"
            )
        report += "\n## Per-brand satisfaction + UI\n\n"
        for s in satisfactions:
            report += (
                f"- {s['brand_id']} {s['brand_name']} ({s.get('country')}): "
                f"score={s.get('final_score')} action={s.get('final_action_engine_score')} "
                f"ui={s.get('final_ui_score')} passed={s.get('final_satisfied')} "
                f"iters={s.get('iterations')}\n"
            )
        write_json(run_dir / "ui_journey_results.json", [s.get("ui_journey") for s in satisfactions])
        (run_dir / "report.md").write_text(report, encoding="utf-8")
        checkpoint()
        print(f"\nDONE: {run_dir}")
        print(f"API calls: {meter['calls']} | Estimated USD: ${meter['usd']:.4f}")
        print(f"Satisfaction passed: {passed_n}/{len(satisfactions)} | mean score {avg_sat:.2f}")
    return run_dir


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="FyBud two-phase 30-brand lab")
    p.add_argument("--mode", choices=["dry-run", "live"], default="dry-run")
    p.add_argument("--brands", type=int, default=3)
    p.add_argument("--only", help="Single brand id e.g. B01")
    p.add_argument("--profile-rounds", type=int, default=4, help="Phase A interview rounds")
    p.add_argument("--rounds", type=int, default=6, help="Phase B discovery rounds")
    p.add_argument(
        "--satisfaction-iters",
        type=int,
        default=2,
        help="Max Phase C demo/feedback iterations per brand",
    )
    p.add_argument(
        "--pass-score",
        type=int,
        default=4,
        help="Satisfaction score >= this counts as pass even if satisfied flag is soft",
    )
    p.add_argument("--dual-brand-agents", action="store_true")
    p.add_argument("--budget-usd", type=float, default=10.0)
    p.add_argument("--fybud-model", default=None)
    p.add_argument("--brand-model", default=None)
    p.add_argument("--seed", type=int, default=42)
    a = p.parse_args()
    if not 1 <= a.brands <= 30:
        p.error("--brands must be 1..30")
    if not 2 <= a.rounds <= 30:
        p.error("--rounds must be 2..30")
    if not 2 <= a.profile_rounds <= 12:
        p.error("--profile-rounds must be 2..12")
    if not 1 <= a.satisfaction_iters <= 5:
        p.error("--satisfaction-iters must be 1..5")
    if not 1 <= a.pass_score <= 5:
        p.error("--pass-score must be 1..5")
    run(a)
