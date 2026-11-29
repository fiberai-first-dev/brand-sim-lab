"""Run a test — presets first, engineering knobs Host-only."""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import streamlit as st

WEBAPP = Path(__file__).resolve().parents[1]
LAB = WEBAPP.parent
for p in (LAB, WEBAPP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from jobs import (  # noqa: E402
    api_key_present,
    list_jobs,
    list_prior_runs,
    refresh_job,
    start_job,
)
from labels import fmt, job_state_label, mode_label  # noqa: E402
from run_data import estimate_cost  # noqa: E402
from run_experiment import load_brands  # noqa: E402
from ui_common import is_host, page_setup, technical_detail  # noqa: E402

st.set_page_config(page_title="Run a test · FyBud Lab", layout="wide")
page_setup("Run a test", "Pick a preset, optionally narrow to one brand, then start.")

key_ok = api_key_present()
brands_catalog = load_brands()
brand_options = {b["id"]: f"{b['id']} — {b['name']} ({b.get('country', '')})" for b in brands_catalog}

PRESETS = {
    "quick": {
        "title": "Quick check",
        "kind": "phase_c",
        "mode": "dry-run",
        "brands": 2,
        "satisfaction_iters": 2,
        "estimate": "~1 min, free, uses stored answers",
        "host_only": False,
    },
    "demo": {
        "title": "Demo on a few brands",
        "kind": "phase_c",
        "mode": "live",
        "brands": 5,
        "satisfaction_iters": 2,
        "estimate": None,  # filled below
        "host_only": False,
    },
    "full_retest": {
        "title": "Full re-test",
        "kind": "phase_c",
        "mode": "live",
        "brands": 30,
        "satisfaction_iters": 2,
        "estimate": None,
        "host_only": False,
    },
    "scratch": {
        "title": "Start from scratch",
        "kind": "full",
        "mode": "live",
        "brands": 30,
        "satisfaction_iters": 2,
        "profile_rounds": 4,
        "rounds": 4,
        "dual_brand_agents": True,
        "estimate": None,
        "host_only": True,
    },
}
PRESETS["demo"]["estimate"] = f"{estimate_cost(5)} · a few minutes"
PRESETS["full_retest"]["estimate"] = f"{estimate_cost(30)} · longer run"
PRESETS["scratch"]["estimate"] = f"{estimate_cost(30, 'full')} · full interview + demo"

# Preset from Home deep-link
override = st.session_state.pop("preset_override", None)
if override and "preset_choice" not in st.session_state:
    st.session_state["preset_choice"] = override

# Feature-request deep link note
req_note = st.session_state.pop("feature_request_note", None)
if req_note and "test_notes" not in st.session_state:
    st.session_state["test_notes"] = req_note

visible = {k: v for k, v in PRESETS.items() if (not v["host_only"]) or is_host()}
preset_keys = list(visible.keys())
default_preset = st.session_state.get("preset_choice", "quick")
if default_preset not in preset_keys:
    default_preset = "quick"

st.markdown("#### Step 1 — Pick a test")
preset_key = st.radio(
    "Preset",
    preset_keys,
    index=preset_keys.index(default_preset),
    format_func=lambda k: f"{visible[k]['title']} — {visible[k]['estimate']}",
    key="preset_choice",
)
preset = visible[preset_key]

if preset["mode"] == "live" and not key_ok:
    st.error("Live tests need an OpenAI key on the host machine (`lab/.env`). Ask the host, or use Quick check.")

st.markdown("#### Step 2 — Optional")
only = st.selectbox(
    "Test only one brand",
    [None] + list(brand_options.keys()),
    format_func=lambda x: "All brands in this preset" if x is None else brand_options[x],
)
notes = st.text_input(
    "What are you testing?",
    key="test_notes",
    placeholder="Optional note saved with this run",
)
requester = st.text_input("Your name", value="teammate")

# Advanced Host knobs
brand_model = "gpt-4o-mini"
fybud_model = "gpt-5-mini"
budget = 5.0 if preset["brands"] <= 5 else (20.0 if preset["brands"] >= 30 else 10.0)
sat_iters = preset["satisfaction_iters"]
pass_score = 4
mode = preset["mode"]
n_brands = preset["brands"]

if is_host():
    with st.expander("Advanced (Host)", expanded=False):
        mode = st.radio("Mode", ["dry-run", "live"], index=0 if preset["mode"] == "dry-run" else 1, horizontal=True)
        brand_model = st.text_input("Brand model", value=brand_model)
        fybud_model = st.text_input("FyBud model", value=fybud_model)
        budget = st.number_input("Budget USD", min_value=0.5, max_value=100.0, value=float(budget))
        sat_iters = st.slider("Feedback rounds", 1, 5, sat_iters, help="How many times we show it and tweak screens")
        pass_score = st.slider("Pilot bar (pass score)", 1, 5, 4)
        n_brands = st.slider("Brand count", 1, 30, n_brands)
else:
    # Teammate hard cap: cannot exceed preset brands / raise budget beyond estimate defaults
    n_brands = min(n_brands, preset["brands"])
    if only:
        n_brands = 1

confirm_scratch = True
if preset_key == "scratch":
    confirm_scratch = st.checkbox(
        "I understand this runs a full interview + demo for many brands and will cost real API spend.",
        value=False,
    )

n_effective = 1 if only else n_brands
mode_friendly = mode_label(mode)
summary = (
    f"We'll show {n_effective} brand{'s' if n_effective != 1 else ''} the action-card demo "
    f"({'practice' if mode == 'dry-run' else 'with real AI agents'}), "
    f"collect feedback for up to {sat_iters} rounds, and save results as "
    f"'{datetime.now().strftime('%b %d')} · {requester or 'teammate'} · {n_effective} brands'."
)
if notes:
    summary += f" Note: {notes}"

st.markdown("#### Confirm")
st.info(summary)

from_run = None
prior = list_prior_runs()
if preset["kind"] == "phase_c":
    if not prior:
        st.error("No prior interview runs on the host. Ask the host to seed a baseline run.")
        st.stop()
    # Prefer known baseline
    from_run = prior[0]
    for p in prior:
        if "20261108_120930_live_30brands" in p.name:
            from_run = p
            break
    if is_host():
        from_run = st.selectbox(
            "Reuse prior interview evidence from",
            prior,
            index=prior.index(from_run) if from_run in prior else 0,
            format_func=lambda p: p.name,
        )

disabled = (mode == "live" and not key_ok) or (preset_key == "scratch" and not confirm_scratch)
if st.button("Start test", type="primary", disabled=disabled):
    opts = {
        "mode": mode,
        "brands": n_effective if only else n_brands,
        "only": only,
        "satisfaction_iters": sat_iters,
        "pass_score": pass_score,
        "budget_usd": budget,
        "brand_model": brand_model if is_host() else None,
        "fybud_model": fybud_model if is_host() else None,
        "notes": notes or "",
        "friendly_summary": summary,
    }
    if preset["kind"] == "phase_c":
        opts["from_run"] = str(from_run)
    else:
        opts["profile_rounds"] = preset.get("profile_rounds", 4)
        opts["rounds"] = preset.get("rounds", 4)
        opts["dual_brand_agents"] = preset.get("dual_brand_agents", True)
    try:
        job = start_job(preset["kind"], opts, requested_by=requester or "teammate")
        st.session_state["last_job"] = job["id"]
        st.success("Test started — see My runs below.")
        st.rerun()
    except Exception as e:  # noqa: BLE001
        st.error("This test didn't finish starting.")
        with technical_detail("Show details"):
            st.exception(e)

st.divider()
st.subheader("My runs")
if st.button("Refresh"):
    st.rerun()

jobs = [refresh_job(j) for j in list_jobs()]
# Teammates see recent jobs; prefer ones they started
mine = [j for j in jobs if (j.get("requested_by") or "") == (requester or "teammate")]
show = mine[:10] if mine else jobs[:8]
if not show:
    st.caption("No tests yet.")
else:
    for j in show:
        state = job_state_label(j.get("state", ""))
        title = j.get("friendly_summary") or j.get("notes") or j.get("id")
        with st.container(border=True):
            st.markdown(f"**{state}** · {title[:160]}")
            st.caption(f"Started {fmt(j.get('started_utc'))} · by {fmt(j.get('requested_by'))}")
            if j.get("state") == "running":
                st.progress(0.45, text="Running…")
            if j.get("state") in ("succeeded", "finished"):
                st.page_link("pages/1_Verdict.py", label="Open verdict")
            if j.get("state") == "failed":
                st.error("This test didn't finish")
                if st.button("Run again", key=f"again_{j['id']}"):
                    st.session_state["preset_choice"] = preset_key
                    st.rerun()
                if is_host():
                    with technical_detail("Show details"):
                        log_path = Path(j.get("log_path", ""))
                        if log_path.exists():
                            st.text("\n".join(log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-60:]))
            if is_host():
                with technical_detail(f"Job {j['id']}"):
                    st.json({k: j[k] for k in ("id", "kind", "state", "cmd", "opts") if k in j})
