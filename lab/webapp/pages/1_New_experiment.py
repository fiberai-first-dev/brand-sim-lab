"""New experiment — 4-step wizard that writes experiment.yaml and starts a run."""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

WEBAPP = Path(__file__).resolve().parents[1]
LAB = WEBAPP.parent
REPO = LAB.parent
for p in (REPO, LAB, WEBAPP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from experiment_io import (  # noqa: E402
    ExperimentExistsError,
    estimate_cost,
    experiment_exists,
    load_library_safe,
    next_fresh_experiment_name,
    prefill_wizard_cfg,
    slugify,
    write_experiment_yaml,
)
from jobs import api_key_present, start_job  # noqa: E402
from labels import mode_label  # noqa: E402
from ui_common import is_host, page_setup, synthetic_caveat, technical_detail  # noqa: E402

st.set_page_config(page_title="New experiment · FyBud Lab", layout="wide")
page_setup(
    "New experiment",
    "Brands → Problem → Proposal → Run. Settings start from your last experiment; the name is always new.",
)

library = load_library_safe()
brand_ids = [b.id for b in library.roster.brands]
brand_labels = {
    b.id: f"{b.id} — {b.identity.name} ({b.identity.country})"
    for b in library.roster.brands
}
problem_ids = sorted(library.problems)
proposal_ids = sorted(library.proposals)
mix_ids = sorted(library.mixes) if getattr(library, "mixes", None) else []

# Prefill settings from "Run again with changes" or last experiment — fresh name.
prefill = st.session_state.pop("wizard_prefill", None)
if prefill and "wizard_cfg" not in st.session_state:
    st.session_state["wizard_cfg"] = prefill_wizard_cfg(prefill)
if "wizard_cfg" not in st.session_state:
    st.session_state["wizard_cfg"] = prefill_wizard_cfg()
if "wizard_step" not in st.session_state:
    st.session_state["wizard_step"] = 1

cfg = st.session_state["wizard_cfg"]
step = int(st.session_state["wizard_step"])

steps = ["Brands", "Problem", "Proposal", "Run"]
cols = st.columns(4)
for i, label in enumerate(steps, start=1):
    mark = "●" if i == step else ("✓" if i < step else "○")
    cols[i - 1].markdown(f"**{mark} {i}. {label}**")

st.divider()

# --- Step 1: Brands ---
if step == 1:
    st.subheader("1 · Brands")
    use_mix = False
    if mix_ids:
        use_mix = st.checkbox("Use a named mix", value=bool((cfg.get("brands") or {}).get("mix")))
    if use_mix:
        mix = st.selectbox(
            "Mix",
            mix_ids,
            index=mix_ids.index((cfg.get("brands") or {}).get("mix"))
            if (cfg.get("brands") or {}).get("mix") in mix_ids
            else 0,
        )
        cfg["brands"] = {"mix": mix, "ids": []}
        st.info(f"Mix **{mix}** → {', '.join(library.mixes[mix].brand_ids)}")
    else:
        current_ids = list((cfg.get("brands") or {}).get("ids") or ["B01", "B02"])
        current_ids = [b for b in current_ids if b in brand_ids] or brand_ids[:2]
        picked = st.multiselect(
            "Brand roster",
            options=brand_ids,
            default=current_ids,
            format_func=lambda i: brand_labels.get(i, i),
        )
        if not picked:
            st.warning("Pick at least one brand.")
        cfg["brands"] = {"ids": picked}
    name = st.text_input("Experiment name", value=str(cfg.get("name") or "new_experiment"))
    cfg["name"] = name
    if experiment_exists(name):
        suggested = next_fresh_experiment_name(slugify(name))
        st.warning(
            f"An experiment named **{slugify(name)}** already exists. "
            f"On the Run step, use **Save as new version** (suggested: `{suggested}`) — "
            "existing experiments are never overwritten."
        )
    st.session_state["wizard_cfg"] = cfg
    if st.button("Next → Problem", type="primary", disabled=not (
        (cfg.get("brands") or {}).get("ids") or (cfg.get("brands") or {}).get("mix")
    )):
        st.session_state["wizard_step"] = 2
        st.rerun()

# --- Step 2: Problem ---
elif step == 2:
    st.subheader("2 · Problem")
    default_p = cfg.get("problem") if cfg.get("problem") in problem_ids else problem_ids[0]
    problem = st.selectbox("Problem card", problem_ids, index=problem_ids.index(default_p))
    spec = library.problems[problem]
    st.markdown(f"**{spec.title}**")
    st.write(spec.one_liner or spec.summary)
    pack = getattr(spec, "pack", None)
    if pack:
        st.caption(f"Uses the **{pack}** data pack (synthetic KPIs + demo).")
    else:
        st.caption("Talk-only — no synthetic data or demo stage.")
    if is_host():
        with technical_detail("Slots needed"):
            st.write(", ".join(spec.slots_needed))
    cfg["problem"] = problem
    st.session_state["wizard_cfg"] = cfg
    c1, c2 = st.columns(2)
    if c1.button("← Brands"):
        st.session_state["wizard_step"] = 1
        st.rerun()
    if c2.button("Next → Proposal", type="primary"):
        st.session_state["wizard_step"] = 3
        st.rerun()

# --- Step 3: Proposal ---
elif step == 3:
    st.subheader("3 · Proposal")
    default_pr = cfg.get("proposal") if cfg.get("proposal") in proposal_ids else proposal_ids[0]
    proposal = st.selectbox("Proposal", proposal_ids, index=proposal_ids.index(default_pr))
    prop = library.proposals[proposal]
    st.markdown(f"**{prop.title}**")
    st.write(prop.summary or "")
    if prop.asks:
        st.markdown("Asks")
        for a in prop.asks:
            st.markdown(f"- {a}")
    cfg["proposal"] = proposal
    st.session_state["wizard_cfg"] = cfg
    c1, c2 = st.columns(2)
    if c1.button("← Problem"):
        st.session_state["wizard_step"] = 2
        st.rerun()
    if c2.button("Next → Run", type="primary"):
        st.session_state["wizard_step"] = 4
        st.rerun()

# --- Step 4: Run ---
else:
    st.subheader("4 · Run")
    run = dict(cfg.get("run") or {})
    conv = dict(cfg.get("conversation") or {})
    mode = st.radio(
        "Mode",
        ["dry-run", "live"],
        index=0 if (run.get("mode") or "dry-run") == "dry-run" else 1,
        format_func=mode_label,
        horizontal=True,
    )
    run["mode"] = mode
    budget = st.number_input(
        "Budget cap (USD)",
        min_value=0.0,
        max_value=50.0,
        value=float(run.get("budget_usd") or 0.5),
        step=0.1,
    )
    run["budget_usd"] = float(budget)
    qa_turns = st.slider("Q&A turns", 0, 8, int(conv.get("qa_turns") or 2))
    conv["qa_turns"] = qa_turns
    change_rounds = st.slider("Change rounds", 0, 3, int(conv.get("change_rounds") or 1))
    conv["change_rounds"] = change_rounds
    demo = st.checkbox("Include demo stage", value=bool(conv.get("demo", True)))
    conv["demo"] = demo
    if is_host():
        with technical_detail("Models & parallelism"):
            run["brand_model"] = st.text_input(
                "Brand model", value=run.get("brand_model") or "gpt-4o-mini"
            )
            run["interviewer_model"] = st.text_input(
                "Interviewer model", value=run.get("interviewer_model") or "gpt-5-mini"
            )
            run["max_parallel"] = st.slider(
                "Max parallel brands", 1, 5, int(run.get("max_parallel") or 5)
            )
    cfg["run"] = run
    cfg["conversation"] = conv
    # Derive stages for talk-only / no demo
    stages = ["context", "pitch", "qa"]
    if demo and getattr(library.problems[cfg["problem"]], "pack", None):
        stages.append("demo")
    if change_rounds > 0:
        stages.append("change_round")
    stages.append("close")
    conv["stages"] = stages
    cfg["conversation"] = conv
    st.session_state["wizard_cfg"] = cfg

    st.info(estimate_cost(cfg))
    if mode == "live" and not api_key_present():
        st.error("Live mode needs a valid OPENAI_API_KEY in lab/.env.")

    brands = cfg.get("brands") or {}
    n = len(brands.get("ids") or []) or (
        len(library.mixes[brands["mix"]].brand_ids) if brands.get("mix") in library.mixes else 0
    )
    st.write(
        f"**{cfg.get('name')}** · {n} brands · {cfg.get('problem')} · {cfg.get('proposal')} · "
        f"{mode_label(mode)}"
    )

    name_taken = experiment_exists(str(cfg.get("name") or ""))
    suggested = next_fresh_experiment_name(slugify(str(cfg.get("name") or "experiment")))
    if name_taken:
        st.warning(
            f"**{slugify(str(cfg.get('name')))}** already exists. "
            f"Choose **Save as new version** to create `{suggested}` — "
            "we never overwrite an existing experiment folder."
        )

    c1, c2, c3 = st.columns(3)
    if c1.button("← Proposal"):
        st.session_state["wizard_step"] = 3
        st.rerun()

    def _start_after_save(path) -> None:
        job = start_job(
            "lab_v2",
            {
                "experiment_path": str(path),
                "mode": mode,
                "brands": n,
                "friendly_summary": f"{path.parent.name} · {mode_label(mode)} · {n} brands",
                "notes": "Started from New experiment wizard",
            },
            requested_by="webapp",
        )
        st.session_state["wizard_cfg"]["name"] = path.parent.name
        st.session_state["selected_run_hint"] = path.parent.name
        st.success(f"Saved `{path.parent.name}` and started run.")
        st.page_link("pages/2_Experiments.py", label="Open Experiments →")

    if name_taken:
        if c2.button("Save as new version", type="primary"):
            path = write_experiment_yaml(cfg, as_new_version=True)
            st.session_state["wizard_cfg"]["name"] = path.parent.name
            st.success(f"Saved new version as `{path.parent.name}`")
            if is_host():
                st.caption(str(path))
        start = c3.button(
            "Save as new version & Start",
            type="primary",
            disabled=(mode == "live" and not api_key_present()),
        )
        if start:
            path = write_experiment_yaml(cfg, as_new_version=True)
            _start_after_save(path)
    else:
        if c2.button("Save experiment.yaml only"):
            try:
                path = write_experiment_yaml(cfg)
            except ExperimentExistsError as e:
                st.error(str(e))
            else:
                st.success(f"Saved `{path.parent.name}`")
                if is_host():
                    st.caption(str(path))
        start = c3.button(
            "Start",
            type="primary",
            disabled=(mode == "live" and not api_key_present()),
        )
        if start:
            try:
                path = write_experiment_yaml(cfg)
            except ExperimentExistsError as e:
                st.error(str(e))
            else:
                _start_after_save(path)

synthetic_caveat()
