"""Brand feedback — scorecards without raw JSON for teammates."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

WEBAPP = Path(__file__).resolve().parents[1]
LAB = WEBAPP.parent
for p in (LAB, WEBAPP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from labels import first_sentences, fmt, run_label_caption, unique_run_labels  # noqa: E402
from run_data import final_history, load_json, load_run, pick_default_run, verdict_runs  # noqa: E402
from ui_common import host_only, is_host, page_setup, technical_detail  # noqa: E402

st.set_page_config(page_title="Brand feedback · FyBud Lab", layout="wide")
page_setup("Brand feedback", "What each brand liked, fought with, and asked for next.")

runs = verdict_runs()
if not runs:
    st.info("No results yet. Start with a Quick check.")
    st.stop()

default = pick_default_run() or runs[0]
label_to_path = unique_run_labels(runs, host=is_host())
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

data = load_run(run_dir)
sats = data["satisfactions"]
brands_by_id = data["brands_by_id"]
if not sats:
    st.info("No brand feedback in this run.")
    st.stop()

# Deep link ?brand=B01
q_brand = None
try:
    q_brand = st.query_params.get("brand")
    if isinstance(q_brand, list):
        q_brand = q_brand[0] if q_brand else None
except Exception:  # noqa: BLE001
    q_brand = None

rows = []
for s in sats:
    bid = s.get("brand_id")
    b = brands_by_id.get(bid, {})
    h = final_history(s)
    journey = s.get("ui_journey") or data["journeys"].get(bid) or {}
    summary = (
        h.get("sentiment_summary")
        or journey.get("sentiment_summary")
        or s.get("persona_vibe")
        or ""
    )
    rows.append(
        {
            "Brand ID": bid,
            "Brand": s.get("brand_name"),
            "Country": s.get("country") or b.get("country") or "",
            "Problem family": b.get("seeded_problem_family") or "",
            "Score": int(s.get("final_score") or 0),
            "Would pilot": "Yes" if s.get("final_satisfied") else "No",
            "Summary": (summary[:120] + "…") if len(summary) > 120 else summary,
        }
    )

df = pd.DataFrame(rows)
fc1, fc2, fc3, fc4 = st.columns(4)
with fc1:
    score_lo, score_hi = st.slider("Score range", 1, 5, (1, 5))
with fc2:
    pilot_f = st.selectbox("Would pilot", ["All", "Yes", "No"])
with fc3:
    countries = ["All"] + sorted({r["Country"] for r in rows if r["Country"]})
    country_f = st.selectbox("Country", countries)
with fc4:
    families = ["All"] + sorted({r["Problem family"] for r in rows if r["Problem family"]})
    family_f = st.selectbox("Problem family", families)

search = st.text_input("Search brand", placeholder="Name or id")

filt = df[
    (df["Score"] >= score_lo)
    & (df["Score"] <= score_hi)
]
if pilot_f != "All":
    filt = filt[filt["Would pilot"] == pilot_f]
if country_f != "All":
    filt = filt[filt["Country"] == country_f]
if family_f != "All":
    filt = filt[filt["Problem family"] == family_f]
if search.strip():
    q = search.strip().lower()
    filt = filt[
        filt["Brand"].str.lower().str.contains(q, na=False)
        | filt["Brand ID"].str.lower().str.contains(q, na=False)
    ]

if filt.empty:
    st.warning("No brands match these filters")
    if st.button("Clear filters"):
        st.rerun()
    st.stop()

st.dataframe(
    filt.drop(columns=["Brand ID"]),
    use_container_width=True,
    hide_index=True,
    column_config={
        "Score": st.column_config.ProgressColumn("Score", min_value=1, max_value=5, format="%d"),
    },
)

ids = list(filt["Brand ID"])
default_idx = 0
if q_brand and q_brand in ids:
    default_idx = ids.index(q_brand)
pick = st.selectbox(
    "Open brand scorecard",
    ids,
    index=default_idx,
    format_func=lambda i: f"{i} — {next(r['Brand'] for r in rows if r['Brand ID']==i)}",
)

s = next(x for x in sats if x.get("brand_id") == pick)
b = brands_by_id.get(pick, {})
h = final_history(s)
journey = s.get("ui_journey") or data["journeys"].get(pick) or {}
hist = s.get("history") or []
first_score = hist[0].get("satisfaction_score") if hist else None
final_score = s.get("final_score")

st.divider()
st.header(f"{s.get('brand_name')}")
st.caption(fmt(s.get("persona_vibe") or b.get("persona", {}).get("locale_vibe")))
c1, c2, c3, c4 = st.columns(4)
c1.metric("Score", f"{fmt(final_score)}/5")
c2.metric("Would pilot", "Yes" if s.get("final_satisfied") else "No")
c3.metric("Would use weekly", "Yes" if journey.get("would_use_weekly") else "No" if "would_use_weekly" in journey else fmt(None))
c4.metric("Country", fmt(s.get("country")))

# Quote of the day — last brand reviewer message
messages = s.get("messages") or []
reviewer_msgs = [m for m in messages if "FyBud" not in (m.get("speaker") or "")]
quote_src = reviewer_msgs[-1]["text"] if reviewer_msgs else (h.get("sentiment_summary") or "")
st.markdown("**Quote of the day**")
st.write(first_sentences(quote_src, 3) or fmt(None))

liked = list(h.get("what_works") or []) + list(journey.get("liked") or [])
friction = list(h.get("gaps") or []) + list(journey.get("friction") or [])
must = list(h.get("must_have_next") or []) + list(journey.get("missing_ui") or [])


def _bullets(items: list, key: str):
    show = items[:5]
    for x in show:
        st.write(f"- {x}")
    if len(items) > 5:
        with st.expander(f"Show all ({len(items)})"):
            for x in items:
                st.write(f"- {x}")
    if not items:
        st.write(fmt(None, "None noted"))


col_a, col_b, col_c = st.columns(3)
with col_a:
    st.markdown("**Liked**")
    _bullets(liked, "liked")
with col_b:
    st.markdown("**Friction**")
    _bullets(friction, "friction")
with col_c:
    st.markdown("**Must have next**")
    _bullets(must, "must")

st.markdown("**Before → after**")
st.write(
    f"Round 1 score: **{fmt(first_score)}** → Final: **{fmt(final_score)}**"
)
adjustments = []
ui_cfg = s.get("final_ui_config") or {}
for block in ui_cfg.get("applied_adjustments") or []:
    adjustments.extend(block.get("changes") or [])
# Also from last history ui_adjustments
if hist:
    adjustments.extend(hist[-1].get("ui_adjustments") or [])
# dedupe preserve order
seen = set()
adj_unique = []
for a in adjustments:
    if a not in seen:
        seen.add(a)
        adj_unique.append(a)
if adj_unique:
    for a in adj_unique:
        st.write(f"- {a}")
else:
    st.write(fmt(None, "No screen changes recorded"))

with st.expander("What the brand tried in the app", expanded=False):
    steps = journey.get("journey_steps") or []
    if not steps:
        st.write(fmt(None))
    else:
        for i, step in enumerate(steps, 1):
            st.write(f"{i}. {step}")

with st.expander("Full conversation", expanded=False):
    if not messages:
        st.write(fmt(None))
    else:
        for m in messages:
            speaker = m.get("speaker") or "Unknown"
            role = "assistant" if "FyBud" in speaker else "user"
            with st.chat_message(role):
                st.caption(f"{speaker} · round {fmt(m.get('round'))}")
                st.write(m.get("text") or "")

with st.expander("Profile & data", expanded=False):
    prof = LAB.parent / "brands" / f"{pick}_{s.get('brand_name')}" / "operating_profile.json"
    # fallback glob
    if not prof.exists():
        matches = list((LAB.parent / "brands").glob(f"{pick}_*/operating_profile.json"))
        prof = matches[0] if matches else None
    if prof and Path(prof).exists():
        st.json(load_json(Path(prof), {}))
    else:
        st.write(fmt(None, "No operating profile on disk for this brand"))

with st.expander("Priority / tiers", expanded=False):
    priority = load_json(run_dir / "brand_priority.json", {})
    queue = priority.get("build_queue") or []
    row = next((r for r in queue if r.get("brand_id") == pick), None)
    if row:
        st.json(row)
    else:
        st.write(fmt(None, "No tier score for this brand in this run"))

with host_only() as show:
    if show:
        with technical_detail("Raw satisfaction JSON (Host)"):
            # Strip huge nested for readability? Spec says st.json expanded=False
            st.json(s)

# Advanced views Host-only
with host_only() as show:
    if show:
        with st.expander("More views (advanced)", expanded=False):
            backlog = load_json(run_dir / "product_backlog.json", [])
            inv = load_json(run_dir / "inventory_results.json", [])
            st.markdown("**Product roadmap**")
            if backlog:
                st.dataframe(pd.DataFrame(backlog), use_container_width=True)
            else:
                st.write(fmt(None))
            st.markdown("**Inventory toy**")
            if inv:
                st.dataframe(pd.DataFrame(inv), use_container_width=True)
            else:
                st.write(fmt(None))
