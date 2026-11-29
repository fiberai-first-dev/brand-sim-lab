"""Phase C — demo built product to brand agents, collect satisfaction + UI journey, iterate."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Callable

from personas import persona_prompt_block
from pydantic import BaseModel, Field

PACKAGES = Path(__file__).resolve().parents[1] / "packages"
if str(PACKAGES) not in sys.path:
    sys.path.insert(0, str(PACKAGES))

from fybud_actions import build_brand_recommendations, render_recommendation_cards  # noqa: E402

FEATURE_TO_MODULES = {
    "SKU-level stockout RCA": ["core_fillrate", "trade_po_rca", "consumer_order_rca"],
    "Automated reorder alerts": ["core_fillrate", "lean_action_engine"],
    "Cross-channel inventory allocation": ["variant_allocation", "consumer_order_rca", "lean_action_engine"],
    "Retail PO commercial validation": ["commercial_validation", "trade_po_rca"],
    "Receiving appointment tracking": ["appointments", "otif_service", "lean_action_engine"],
    "Warehouse picking exception detection": ["picking_exceptions", "lean_action_engine"],
    "Expiry-aware replenishment": ["expiry_replenishment", "lean_action_engine"],
    "Stock transfer delay monitoring": ["sto_transfers"],
    "OTIF service dashboard": ["otif_service"],
    "Supplier lead-time monitoring": ["sto_transfers", "core_fillrate", "lean_action_engine"],
    "Demand variability alerts": ["core_fillrate"],
}

FAMILY_MODULES = {
    "stock availability": ["core_fillrate", "trade_po_rca", "consumer_order_rca", "otif_service", "lean_action_engine"],
    "allocation": [
        "core_fillrate",
        "trade_po_rca",
        "consumer_order_rca",
        "variant_allocation",
        "otif_service",
        "lean_action_engine",
    ],
    "supplier delays": ["core_fillrate", "sto_transfers", "otif_service", "lean_action_engine"],
    "appointments": ["core_fillrate", "trade_po_rca", "appointments", "otif_service", "lean_action_engine"],
    "master-data validation": ["core_fillrate", "trade_po_rca", "commercial_validation", "lean_action_engine"],
    "picking": ["core_fillrate", "trade_po_rca", "picking_exceptions", "lean_action_engine"],
    "expiry planning": ["core_fillrate", "expiry_replenishment", "otif_service", "lean_action_engine"],
    "variant allocation": ["core_fillrate", "variant_allocation", "consumer_order_rca", "lean_action_engine"],
}


class SatisfactionFeedback(BaseModel):
    satisfaction_score: int = Field(ge=1, le=5, description="1=reject, 5=delighted")
    satisfied: bool = Field(description="True if brand would pilot/adopt this version")
    what_works: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    must_have_next: list[str] = Field(
        default_factory=list,
        description="Concrete product changes required before satisfaction",
    )
    sentiment_summary: str = ""
    action_engine_score: int = Field(
        default=3,
        ge=1,
        le=5,
        description="1-5 score for Lean Action Engine recommendation cards specifically",
    )
    ui_score: int = Field(default=3, ge=1, le=5, description="1-5 score for Streamlit UI usability")


class UiJourneyFeedback(BaseModel):
    ui_score: int = Field(ge=1, le=5, description="Overall UI satisfaction 1-5")
    would_use_weekly: bool = Field(description="Would ops open this UI at least weekly?")
    journey_steps: list[str] = Field(
        default_factory=list,
        description="Ordered textual simulation of tabs clicked and what they looked for",
    )
    liked: list[str] = Field(default_factory=list)
    friction: list[str] = Field(default_factory=list)
    missing_ui: list[str] = Field(default_factory=list)
    recommendation_panel_take: str = ""
    sentiment_summary: str = ""


def initial_modules(brand: dict, review: dict) -> list[str]:
    mods: list[str] = ["core_fillrate", "otif_service", "lean_action_engine"]
    family = brand.get("seeded_problem_family", "stock availability")
    mods.extend(FAMILY_MODULES.get(family, []))
    for feat in review.get("features") or []:
        name = feat.get("feature") if isinstance(feat, dict) else str(feat)
        mods.extend(FEATURE_TO_MODULES.get(name, []))
    seen = set()
    out = []
    for m in mods:
        if m not in seen:
            seen.add(m)
            out.append(m)
    return out


def default_ui_config() -> dict:
    """Presentation-only UI state. No new product capabilities between Phase C iters."""
    return {
        "version": 1,
        "tab_order": [
            "Monthly KPIs",
            "Trade PO RCA",
            "PO lines / waterfall",
            "Causes",
            "Recommendations",
            "Outcomes",
            "Profile",
            "Manifest",
        ],
        "landing_tab": "Monthly KPIs",
        "recommendations_first": False,
        "causes_channel_filter": False,
        "causes_confidence_filter": False,
        "causes_sku_search": False,
        "compact_tables": False,
        "show_priority_component_breakdown": False,
        "highlight_data_gaps": True,
        "outcomes_noncausal_banner": True,
        "export_recommendations_csv": False,
        "sticky_kpi_summary": True,
        "show_owner_needs_review_badge": True,
        "rec_card_expand_rationale": False,
        "hide_dense_profile_by_default": False,
        "applied_adjustments": [],
        "policy": (
            "Between Phase C iterations only UI/presentation adjustments are applied. "
            "No new features, tickets, writebacks, or capability scope expansion."
        ),
    }


def apply_ui_adjustments(
    ui_config: dict,
    gaps: list[str],
    must_haves: list[str],
    *,
    iteration: int,
) -> tuple[dict, list[str]]:
    """Map reviewer feedback → concrete Streamlit UI tweaks (not new features)."""
    text = " ".join(gaps + must_haves).lower()
    cfg = dict(ui_config)
    notes: list[str] = []

    def _on(key: str, note: str):
        if not cfg.get(key):
            cfg[key] = True
            notes.append(note)

    if any(k in text for k in ("filter", "channel filter", "slice by channel", "segment")):
        _on("causes_channel_filter", "Added channel filter on Causes tab")
    if any(k in text for k in ("confidence", "high-confidence", "noise", "too many rows")):
        _on("causes_confidence_filter", "Added confidence filter on Causes tab")
    if any(k in text for k in ("sku search", "search sku", "find sku", "lookup sku")):
        _on("causes_sku_search", "Added SKU search on Causes / PO lines")
    if any(k in text for k in ("dense", "clutter", "mobile", "compact", "hard to scan", "overwhelm")):
        _on("compact_tables", "Switched tables to compact density")
    if any(
        k in text
        for k in (
            "priority",
            "rationale",
            "why this score",
            "scoring",
            "transparency",
            "explain priority",
        )
    ):
        _on("show_priority_component_breakdown", "Show priority component breakdown on recommendation cards")
        _on("rec_card_expand_rationale", "Expandable priority rationale on each card")
    if any(k in text for k in ("data gap", "missing field", "insufficient evidence", "unknown")):
        _on("highlight_data_gaps", "Visually highlight data gaps on recommendation cards")
    if any(k in text for k in ("outcome", "roi", "uplift", "causal", "measure", "before/after", "caveat")):
        _on("outcomes_noncausal_banner", "Stronger non-causal / measurement caveat banner on Outcomes")
    if any(k in text for k in ("export", "csv", "download", "share with finance")):
        _on("export_recommendations_csv", "Added Export recommendations CSV control")
    if any(
        k in text
        for k in (
            "recommendation first",
            "action first",
            "land on recommendation",
            "start on action",
            "too many tabs",
            "tab order",
            "find recommendation",
        )
    ):
        if not cfg.get("recommendations_first"):
            cfg["recommendations_first"] = True
            order = [
                "Recommendations",
                "Outcomes",
                "Causes",
                "PO lines / waterfall",
                "Trade PO RCA",
                "Monthly KPIs",
                "Profile",
                "Manifest",
            ]
            cfg["tab_order"] = order
            cfg["landing_tab"] = "Recommendations"
            notes.append("Moved Recommendations + Outcomes to front of tab order (landing = Recommendations)")
    if any(k in text for k in ("owner", "who acts", "needs_review", "role unclear")):
        _on("show_owner_needs_review_badge", "Emphasize owner + needs_review badge on cards")
    if any(k in text for k in ("profile clutter", "hide profile", "less json", "json noise")):
        _on("hide_dense_profile_by_default", "Collapse Profile JSON by default")

    # Always keep policy explicit; if nothing matched, apply a safe usability default once
    if not notes:
        if not cfg.get("show_priority_component_breakdown"):
            _on("show_priority_component_breakdown", "Default UX pass: show priority component breakdown")
        if not cfg.get("causes_channel_filter"):
            _on("causes_channel_filter", "Default UX pass: Causes channel filter")

    history = list(cfg.get("applied_adjustments") or [])
    history.append({"after_iteration": iteration, "changes": notes})
    cfg["applied_adjustments"] = history
    return cfg, notes


def describe_ui_config(ui_config: dict) -> str:
    order = ui_config.get("tab_order") or []
    lines = [
        f"Landing tab: {ui_config.get('landing_tab')}",
        f"Tab order: {' → '.join(order)}",
        f"Causes channel filter: {ui_config.get('causes_channel_filter')}",
        f"Causes confidence filter: {ui_config.get('causes_confidence_filter')}",
        f"SKU search: {ui_config.get('causes_sku_search')}",
        f"Compact tables: {ui_config.get('compact_tables')}",
        f"Priority component breakdown on cards: {ui_config.get('show_priority_component_breakdown')}",
        f"Expandable rationale: {ui_config.get('rec_card_expand_rationale')}",
        f"Highlight data gaps: {ui_config.get('highlight_data_gaps')}",
        f"Outcomes non-causal banner: {ui_config.get('outcomes_noncausal_banner')}",
        f"Export recommendations CSV: {ui_config.get('export_recommendations_csv')}",
        f"Owner needs_review badge: {ui_config.get('show_owner_needs_review_badge')}",
        f"Collapse Profile JSON: {ui_config.get('hide_dense_profile_by_default')}",
    ]
    return "\n".join(f"- {x}" for x in lines)


def build_streamlit_ui_walkthrough(brand: dict, modules: list[str], ui_config: dict | None = None) -> str:
    name = brand["name"]
    ui_config = ui_config or default_ui_config()
    return (
        f"STREAMLIT UI WALKTHROUGH — {name} Brand App / Brand Hub\n"
        "You are evaluating the actual product UI shape (textually simulate using it).\n\n"
        "Layout:\n"
        f"- Sidebar: brand switcher dropdown (hub), brand meta ({brand.get('country')}, "
        f"{brand.get('industry')}, channels, enabled modules: {', '.join(modules)}).\n"
        "- Top metrics: Channels count, Avg accepted fill %, Avg on-time unit fill %.\n"
        "- Chart: Channel fill vs on-time bar chart.\n"
        "Current UI configuration (presentation only — same capabilities as before):\n"
        f"{describe_ui_config(ui_config)}\n\n"
        "Capabilities unchanged: diagnosis tables + Lean Action recommendation cards + "
        "observational outcomes. No tickets / writebacks.\n"
        "Task: textually simulate your user journey (which tab you open first, what you click next, "
        "what you look for, where you get stuck) and give your honest take on the UI."
    )


def build_demo_brief(
    brand: dict,
    profile_dump: dict,
    review: dict,
    fingerprint: str,
    modules: list[str],
    iteration: int,
    prior_gaps: list[str] | None = None,
    action_payload: dict | None = None,
    improvisation_notes: list[str] | None = None,
    ui_config: dict | None = None,
) -> str:
    feats = [f.get("feature") for f in (review.get("features") or []) if isinstance(f, dict)]
    cards = render_recommendation_cards(action_payload) if action_payload else "(no cards generated)"
    ui_config = ui_config or default_ui_config()
    return (
        f"PRODUCT DEMO BRIEF — iteration {iteration} for {brand['name']}\n"
        f"Market: {brand['country']} / {brand['industry']} / {brand.get('arr_band_label','')}\n"
        f"Your operating KPI fingerprint (from YOUR synthetic data): {fingerprint}\n"
        f"Primary pain addressed: {brand.get('primary_pain')}\n"
        f"Modules enabled in this build: {', '.join(modules)}\n"
        f"Discovery-proposed capabilities (context only — not newly built between iters): "
        f"{', '.join(feats) or 'n/a'}\n\n"
        "=== EXISTING DIAGNOSIS SURFACES ===\n"
        "Screens: Channel fill vs on-time scorecard; Monthly KPIs; Trade PO RCA; "
        "PO-line quantity waterfall; Causes table; Operating profile.\n"
        "Explicitly separates accepted fill rate from on-time unit fill "
        "(not the same as OTIF order metric).\n\n"
        "=== SOLUTION EXTENSION — Lean Owner & Action Recommendation Engine ===\n"
        "Read-only POC with exactly five capabilities:\n"
        "  M1 Ownership configuration — brand-specific cause→role (optional person; no assignment queue)\n"
        "  M2 Action playbooks — root-cause→intervention templates with prerequisites & guardrails\n"
        "  M3 Prioritized recommendations — ranked explanation-rich cards (max 3) with impact range\n"
        "  M4 Optional recommendation log — append-only snapshots + optional useful/not_useful feedback\n"
        "  M5 Outcome measurement — observational before/after from later data; no causal ROI claims\n"
        "Explicitly NOT built: tickets, escalations, writebacks, reminders, owner inbox.\n\n"
        f"{cards}\n\n"
        "=== STREAMLIT UI (this iteration) ===\n"
        f"{describe_ui_config(ui_config)}\n\n"
        "ITERATION POLICY: Between feedback rounds we only adjust UI/presentation "
        "(filters, tab order, card clarity, export, caveats). We do NOT add new product features "
        "from wishlists in this loop.\n"
        f"Constraint respected in scope notes: {brand.get('constraint')}\n"
        f"Prior gaps still open: {'; '.join(prior_gaps or []) or 'none'}\n"
        f"UI adjustments since last iter: {'; '.join(improvisation_notes or []) or 'initial UI'}\n"
        "This is a fictional prototype demo — evaluate whether YOU would pilot it.\n"
        "Judge diagnosis, recommendation cards, AND the UI presentation."
    )


def write_brand_product_manifest(
    brands_root: Path,
    brand: dict,
    modules: list[str],
    review: dict,
    satisfaction: dict | None,
    tier: str = "B",
    action_payload: dict | None = None,
    ui_config: dict | None = None,
):
    folder = brands_root / f"{brand['id']}_{brand['name']}"
    folder.mkdir(parents=True, exist_ok=True)
    manifest = {
        "brand_id": brand["id"],
        "brand_name": brand["name"],
        "region": brand["region"],
        "country": brand["country"],
        "industry": brand["industry"],
        "tier": tier,
        "enabled_modules": modules,
        "channels": brand.get("channels", []),
        "arr_band_label": brand.get("arr_band_label"),
        "data_path": f"brands/{brand['id']}_{brand['name']}/data",
        "discovery_features": [
            f.get("feature") for f in (review.get("features") or []) if isinstance(f, dict)
        ],
        "satisfaction": satisfaction,
        "persona_vibe": (brand.get("persona") or {}).get("locale_vibe"),
        "lean_action_engine": {
            "enabled": "lean_action_engine" in modules,
            "card_count": (action_payload or {}).get("card_count"),
            "family": (action_payload or {}).get("family"),
        },
        "ui_config_path": f"brands/{brand['id']}_{brand['name']}/ui_config.json",
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    if action_payload is not None:
        (folder / "lean_recommendations.json").write_text(
            json.dumps(action_payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    if ui_config is not None:
        (folder / "ui_config.json").write_text(
            json.dumps(ui_config, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    return manifest


def dry_satisfaction(brand: dict, iteration: int, modules: list[str]) -> SatisfactionFeedback:
    if iteration == 1:
        return SatisfactionFeedback(
            satisfaction_score=3,
            satisfied=False,
            what_works=["Channel scorecard", "Owner-mapped recommendation cards"],
            gaps=[
                "UI is dense — hard to scan on mobile",
                "Priority rationale not obvious on recommendation cards",
                "Need channel filter on Causes and land on Recommendations first",
            ],
            must_have_next=[
                "Show priority component breakdown",
                "Add Causes channel filter",
                "Put Recommendations tab first",
            ],
            sentiment_summary=(
                f"{brand['country']} Ops likes the lean action cards but wants UI clarity "
                "before piloting — not asking for new features in this loop."
            ),
            action_engine_score=3,
            ui_score=2,
        )
    return SatisfactionFeedback(
        satisfaction_score=4,
        satisfied=True,
        what_works=[
            "Recommendations-first tab order",
            "Priority breakdown visible",
            "Causes channel filter",
            "Same lean action capabilities without scope creep",
        ],
        gaps=[],
        must_have_next=[],
        sentiment_summary=f"{brand['country']} team would run a limited pilot after the UI pass.",
        action_engine_score=4,
        ui_score=4,
    )


def dry_ui_journey(brand: dict) -> UiJourneyFeedback:
    return UiJourneyFeedback(
        ui_score=4,
        would_use_weekly=True,
        journey_steps=[
            "Open hub → select brand in sidebar",
            "Scan top fill vs on-time metrics",
            "Open Causes tab",
            "Open Recommendations tab and read top card",
            "Check Outcomes tab for measurement caveats",
        ],
        liked=["Clear tab order", "Recommendation owner + action visible"],
        friction=["Tables dense on mobile", "Want filters on Causes"],
        missing_ui=["SKU search", "Export recommendation CSV"],
        recommendation_panel_take="Useful as a read-only decision aid; not a ticket tool — good.",
        sentiment_summary=f"(dry-run) {brand['name']} UI journey is workable for weekly ops review.",
    )


def _parse_model(client, *, model: str, instructions: str, input_text: str, text_format, meter: dict):
    parse_kwargs = dict(
        model=model,
        store=False,
        max_output_tokens=1400,
        instructions=instructions,
        input=input_text,
        text_format=text_format,
    )
    if any(x in model for x in ("gpt-5", "gpt-6", "o1", "o3")):
        parse_kwargs["reasoning"] = {"effort": "low"}
    parsed = client.responses.parse(**parse_kwargs)
    used_in = getattr(getattr(parsed, "usage", None), "input_tokens", 0) or 0
    used_out = getattr(getattr(parsed, "usage", None), "output_tokens", 0) or 0
    meter["calls"] += 1
    meter["tokens_in"] += used_in
    meter["tokens_out"] += used_out
    rates = {
        "gpt-5-mini": (0.25, 2.00),
        "gpt-4o-mini": (0.15, 0.60),
        "gpt-5": (1.25, 10.00),
        "gpt-4o": (2.50, 10.00),
    }
    ir, orr = rates.get(model, (0.25, 2.00))
    meter["usd"] += (used_in * ir + used_out * orr) / 1e6
    return parsed.output_parsed


def run_phase_c(
    *,
    mode: str,
    brand: dict,
    review: dict,
    fingerprint: str,
    profile_dump: dict,
    client,
    brand_model: str,
    fybud_model: str,
    live_call: Callable,
    meter: dict,
    cap: float,
    max_iters: int,
    pass_score: int,
    brands_root: Path,
    dump_event: Callable,
    run_dir: Path,
    data_dir: Path | None = None,
) -> dict:
    """Returns satisfaction result dict with history + UI journey.

    Between iterations (max 2): apply UI/presentation adjustments only.
    Do not add new product features from brand wishlists.
    """
    max_iters = min(int(max_iters), 2)
    modules = initial_modules(brand, review)
    ui_config = default_ui_config()
    history: list[dict] = []
    messages: list[dict] = []
    final = None
    persona_block = persona_prompt_block(brand)
    data_path = Path(data_dir or review.get("data_dir") or (brands_root / f"{brand['id']}_{brand['name']}" / "data"))
    improvisation_notes: list[str] = []
    action_payload = build_brand_recommendations(
        brand,
        data_path,
        profile=profile_dump,
        review=review,
        log_dir=run_dir / "recommendation_logs",
        max_cards=3,
    )
    write_json = lambda p, o: p.write_text(json.dumps(o, indent=2, ensure_ascii=False), encoding="utf-8")
    (run_dir / "lean_actions").mkdir(parents=True, exist_ok=True)
    (run_dir / "ui_configs").mkdir(parents=True, exist_ok=True)
    write_json(run_dir / "lean_actions" / f"{brand['id']}_recommendations.json", action_payload)

    for iteration in range(1, max_iters + 1):
        print(f"  Phase C — product+UI satisfaction loop (iter {iteration}/{max_iters})")
        prior_gaps = history[-1]["gaps"] if history else []
        # Same recommendation capabilities each iter; only UI config may change
        action_payload = build_brand_recommendations(
            brand,
            data_path,
            profile=profile_dump,
            review=review,
            log_dir=run_dir / "recommendation_logs",
            max_cards=3,
        )
        demo = build_demo_brief(
            brand,
            profile_dump,
            review,
            fingerprint,
            modules,
            iteration,
            prior_gaps,
            action_payload=action_payload,
            improvisation_notes=improvisation_notes,
            ui_config=ui_config,
        )
        write_brand_product_manifest(
            brands_root,
            brand,
            modules,
            review,
            None,
            action_payload=action_payload,
            ui_config=ui_config,
        )
        write_json(run_dir / "ui_configs" / f"{brand['id']}_ui_config_iter{iteration}.json", ui_config)

        if mode == "dry-run":
            fb = dry_satisfaction(brand, iteration, modules)
            brand_text = (
                f"(dry-run) Score {fb.satisfaction_score}/5. Satisfied={fb.satisfied}. "
                f"ActionEngine={fb.action_engine_score}/5 UI={fb.ui_score}/5. "
                f"Gaps: {', '.join(fb.gaps) or 'none'}. {fb.sentiment_summary}"
            )
            fy_text = (
                "Thanks — we will adjust the Streamlit UI only (filters, tab order, card clarity, "
                "export/caveats). Same Lean Action capabilities; no new features this round."
                if not fb.satisfied
                else "Glad this meets your pilot bar. We'll lock this UI config + recommendation set."
            )
        else:
            role = "Operations Lead" if iteration % 2 == 1 else "Finance Lead"
            brand_text = live_call(
                client,
                model=brand_model,
                instructions=(
                    f"You are the {role} of {brand['name']}, a FICTIONAL {brand['industry']} brand in "
                    f"{brand['country']}.\n{persona_block}\n"
                    "FyBud demoed (1) fill-rate RCA diagnosis, (2) Lean Action Recommendation Engine "
                    "(owner + playbook + priority + measurement; NO tickets), and (3) the Streamlit UI. "
                    "Judge whether you would pilot THIS version. Prefer feedback we can take as UI/"
                    "presentation fixes (filters, tab order, denser/clearer cards, export, caveats). "
                    "Do not demand brand-new product features in this 2-iteration loop. "
                    "Speak in your local communication style. 4-8 sentences."
                ),
                input_text=f"{demo}\n\nReply in character as {role}.",
                max_output=1100,
                meter=meter,
                cap=cap,
            )
            assert client is not None
            fb = _parse_model(
                client,
                model=fybud_model,
                instructions=(
                    "Extract satisfaction with diagnosis + Lean Action Engine + Streamlit UI. "
                    "satisfied=true only if they clearly would pilot/adopt this version. "
                    "Score overall 1-5, action_engine_score, ui_score. "
                    "Prefer gaps/must_haves that are UI/presentation adjustments "
                    "(filters, tab order, clarity, export, caveats) rather than new product features."
                ),
                input_text=f"DEMO:\n{demo}\n\nBRAND REPLY:\n{brand_text}",
                text_format=SatisfactionFeedback,
                meter=meter,
            ) or SatisfactionFeedback(
                satisfaction_score=3,
                satisfied=False,
                gaps=["unparsed feedback"],
                sentiment_summary=brand_text[:240],
            )

            fy_text = live_call(
                client,
                model=fybud_model,
                instructions=(
                    "You are FyBud responding to product feedback. Acknowledge local expectations. "
                    "If not satisfied, commit only to UI/presentation adjustments "
                    "(tab order, filters, card clarity, export, non-causal banners) — "
                    "explicitly say you are NOT adding new product features in this loop. "
                    "If satisfied, confirm pilot scope. 2-5 sentences. No fake uplift numbers."
                ),
                input_text=(
                    f"Brand: {brand['name']} ({brand['country']}).\nUI config: {json.dumps(ui_config)}\n"
                    f"Feedback: score={fb.satisfaction_score}, satisfied={fb.satisfied}, "
                    f"ui={fb.ui_score}, action_engine={fb.action_engine_score}, gaps={fb.gaps}, "
                    f"must_haves={fb.must_have_next}\nRespond."
                ),
                max_output=700,
                meter=meter,
                cap=cap,
            )

        bmsg = {
            "phase": "C",
            "speaker": f"{brand['name']} — reviewer",
            "text": brand_text,
            "round": iteration,
        }
        fmsg = {"phase": "C", "speaker": "FyBud", "text": fy_text, "round": iteration}
        messages.extend([bmsg, fmsg])
        dump_event(run_dir / "events.jsonl", {"brand_id": brand["id"], **bmsg})
        dump_event(run_dir / "events.jsonl", {"brand_id": brand["id"], **fmsg})

        entry = {
            "iteration": iteration,
            "modules": list(modules),
            "ui_config": dict(ui_config),
            "satisfaction_score": fb.satisfaction_score,
            "satisfied": fb.satisfied,
            "action_engine_score": fb.action_engine_score,
            "ui_score": fb.ui_score,
            "what_works": fb.what_works,
            "gaps": fb.gaps,
            "must_have_next": fb.must_have_next,
            "sentiment_summary": fb.sentiment_summary,
            "ui_adjustments": list(improvisation_notes),
            "recommendation_ids": [c.get("recommendation_id") for c in action_payload.get("recommendations") or []],
        }
        history.append(entry)
        final = entry

        passed = fb.satisfied or fb.satisfaction_score >= pass_score
        if passed:
            break
        ui_config, notes = apply_ui_adjustments(
            ui_config, fb.gaps, fb.must_have_next, iteration=iteration
        )
        improvisation_notes = notes
        write_brand_product_manifest(
            brands_root,
            brand,
            modules,
            review,
            None,
            action_payload=action_payload,
            ui_config=ui_config,
        )
        write_json(run_dir / "ui_configs" / f"{brand['id']}_ui_config_after_iter{iteration}.json", ui_config)
        print(f"    UI adjustments: {notes}")

    # ----- UI journey simulation (after product loop, on final UI) -----
    print("  Phase C — Streamlit UI journey simulation")
    ui_walk = build_streamlit_ui_walkthrough(brand, modules, ui_config=ui_config)
    if mode == "dry-run":
        ui_fb = dry_ui_journey(brand)
        ui_text = (
            f"(dry-run) UI {ui_fb.ui_score}/5 weekly={ui_fb.would_use_weekly}. "
            f"Journey: {' → '.join(ui_fb.journey_steps)}. {ui_fb.sentiment_summary}"
        )
    else:
        role = "Operations Lead"
        ui_text = live_call(
            client,
            model=brand_model,
            instructions=(
                f"You are the {role} of {brand['name']} in {brand['country']}.\n{persona_block}\n"
                "Textually SIMULATE using the Streamlit brand UI described below. "
                "Narrate which tabs you open, in what order, what you look for on each, "
                "and your honest take on usability — especially the new Recommendations and Outcomes tabs. "
                "4-10 sentences, local style."
            ),
            input_text=(
                f"{ui_walk}\n\n"
                f"Latest recommendation summary:\n{render_recommendation_cards(action_payload)[:1800]}\n\n"
                "Simulate your journey and critique the UI."
            ),
            max_output=1200,
            meter=meter,
            cap=cap,
        )
        ui_fb = _parse_model(
            client,
            model=fybud_model,
            instructions=(
                "Extract structured UI journey feedback from the brand's simulated Streamlit walkthrough. "
                "Capture ordered journey_steps, liked, friction, missing_ui, recommendation_panel_take, "
                "ui_score 1-5, would_use_weekly."
            ),
            input_text=f"UI WALKTHROUGH SPEC:\n{ui_walk}\n\nBRAND UI SIMULATION:\n{ui_text}",
            text_format=UiJourneyFeedback,
            meter=meter,
        ) or UiJourneyFeedback(
            ui_score=3,
            would_use_weekly=False,
            journey_steps=["unparsed"],
            sentiment_summary=ui_text[:240],
        )

    ui_msg = {
        "phase": "C_UI",
        "speaker": f"{brand['name']} — UI reviewer",
        "text": ui_text,
        "round": 1,
    }
    messages.append(ui_msg)
    dump_event(run_dir / "events.jsonl", {"brand_id": brand["id"], **ui_msg})

    ui_out = {
        "brand_id": brand["id"],
        "brand_name": brand["name"],
        "ui_score": ui_fb.ui_score,
        "would_use_weekly": ui_fb.would_use_weekly,
        "journey_steps": ui_fb.journey_steps,
        "liked": ui_fb.liked,
        "friction": ui_fb.friction,
        "missing_ui": ui_fb.missing_ui,
        "recommendation_panel_take": ui_fb.recommendation_panel_take,
        "sentiment_summary": ui_fb.sentiment_summary,
        "raw_simulation": ui_text,
    }
    (run_dir / "ui_journeys").mkdir(parents=True, exist_ok=True)
    write_json(run_dir / "ui_journeys" / f"{brand['id']}_ui_journey.json", ui_out)

    # Fold UI score into final entry display
    if final is not None:
        final["ui_score"] = ui_fb.ui_score

    write_json(run_dir / "ui_configs" / f"{brand['id']}_ui_config_final.json", ui_config)
    ui_out["final_ui_config"] = ui_config

    sat_out = {
        "brand_id": brand["id"],
        "brand_name": brand["name"],
        "country": brand["country"],
        "final_satisfied": bool(final and (final["satisfied"] or final["satisfaction_score"] >= pass_score)),
        "final_score": final["satisfaction_score"] if final else None,
        "final_action_engine_score": final.get("action_engine_score") if final else None,
        "final_ui_score": ui_fb.ui_score,
        "final_modules": modules,
        "final_ui_config": ui_config,
        "iterations": len(history),
        "history": history,
        "messages": messages,
        "ui_journey": ui_out,
        "lean_action_engine": {
            "card_count": action_payload.get("card_count"),
            "recommendation_ids": [c.get("recommendation_id") for c in action_payload.get("recommendations") or []],
            "requirement_trace": action_payload.get("requirement_trace"),
        },
        "persona_vibe": (brand.get("persona") or {}).get("locale_vibe"),
        "solution_extension": "Lean Owner & Action Recommendation Engine v1",
        "iteration_policy": "UI/presentation adjustments only between iters; max 2; no new features",
    }
    write_brand_product_manifest(
        brands_root,
        brand,
        modules,
        review,
        {
            "final_satisfied": sat_out["final_satisfied"],
            "final_score": sat_out["final_score"],
            "final_ui_score": sat_out["final_ui_score"],
            "iterations": sat_out["iterations"],
            "history": history,
        },
        action_payload=action_payload,
        ui_config=ui_config,
    )
    return sat_out
