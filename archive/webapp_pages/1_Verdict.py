"""Verdict — headline answer for the selected experiment run."""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

WEBAPP = Path(__file__).resolve().parents[1]
LAB = WEBAPP.parent
for p in (LAB, WEBAPP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from labels import fmt, run_label_caption, unique_run_labels  # noqa: E402
from run_data import (  # noqa: E402
    breakdown_table,
    load_run,
    pick_default_run,
    score_distribution,
    verdict_runs,
    would_pilot_count,
)
from ui_common import (  # noqa: E402
    glossary_tip,
    host_only,
    is_host,
    page_setup,
    synthetic_caveat,
    technical_detail,
)

st.set_page_config(page_title="Verdict · FyBud Lab", layout="wide")
page_setup("Verdict", "What brands would pilot — and what they asked for next.")

runs = verdict_runs()
if not runs:
    st.info("No results yet. Start with a Quick check.")
    if st.button("Try a quick test"):
        st.session_state["preset_override"] = "quick"
        st.switch_page("pages/3_Run_a_test.py")
    st.stop()

default = pick_default_run() or runs[0]
label_to_path = unique_run_labels(runs, host=is_host())
# Prefer default run's label
default_label = next(
    (lab for lab, path in label_to_path.items() if path.resolve() == default.resolve()),
    next(iter(label_to_path)),
)
choices = list(label_to_path.keys())
selected_label = st.selectbox(
    "Test run",
    choices,
    index=choices.index(default_label) if default_label in choices else 0,
    help="Each row is a finished test with brand feedback. Times distinguish same-day runs.",
)
run_dir = label_to_path[selected_label]
if is_host():
    st.caption(run_label_caption(run_dir))
st.caption(f"{len(choices)} finished test{'s' if len(choices) != 1 else ''} with feedback")

data = load_run(run_dir)
cfg = data["config"]
sats = data["satisfactions"]
pass_score = int(cfg.get("pass_score") or 4)
passed, total = would_pilot_count(sats, pass_score)

if not total:
    st.info("This run has no brand feedback yet.")
    st.stop()

pct = int(round(100 * passed / total))
st.markdown(f"## {passed} of {total} brands would pilot this ({pct}%)")
st.caption(
    f"A brand 'would pilot' when its final satisfaction score is ≥ {pass_score}/5 "
    f"({glossary_tip('Pass score')[0]})."
)

st.subheader("Score distribution")
dist = score_distribution(sats)
chart_df = pd.DataFrame({"Score": list(dist.keys()), "Brands": list(dist.values())}).set_index("Score")
st.bar_chart(chart_df)

st.subheader("Breakdown by brand type")
rows = breakdown_table(sats, data["brands_by_id"])
if rows:
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
else:
    st.write(fmt(None))

synthetic_caveat()

with host_only() as show:
    if show:
        st.divider()
        st.subheader("Host details")
        usage = data["usage"]
        spend = usage.get("estimated_cost_usd", usage.get("usd"))
        st.write("Run folder:", run_dir.name)
        st.write("API spend:", f"${spend:.4f}" if spend is not None else fmt(None))
        st.write("Models:", cfg.get("brand_model"), "/", cfg.get("fybud_model"))
        st.write("Phases:", ", ".join(cfg.get("phases") or []) or fmt(None))
        with technical_detail("Raw experiment.json"):
            st.json(cfg)
