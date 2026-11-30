"""New test — one page, idea first (docs/LAB_UX_REDESIGN.md)."""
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

from cache_helpers import cached_library, clear_run_cache  # noqa: E402
from experiment_io import (  # noqa: E402
    auto_test_name,
    estimate_cost,
    next_fresh_experiment_name,
    slugify,
    write_experiment_yaml,
    write_problem_yaml,
    write_proposal_yaml,
)
from jobs import api_key_present, start_job  # noqa: E402
from tidy import tidy_idea, tidy_problem  # noqa: E402
from ui_common import page_header  # noqa: E402

DEFAULT_ASKS = (
    "Would you pilot this?\n"
    "What would you pay per month?\n"
    "What data would you refuse to share?"
)

WIDGET_DEFAULTS = {
    "nt_problem_template": "",
    "nt_problem_title": "",
    "nt_who": "",
    "nt_how_shows": "",
    "nt_how_measured": "",
    "nt_idea_template": "",
    "nt_idea_title": "",
    "nt_pitch": "",
    "nt_does": "",
    "nt_not": "",
    "nt_asks": DEFAULT_ASKS,
    "nt_demo": "Fill-rate dashboard",
    "nt_mode": "dry-run",
    "nt_budget": 0.5,
    "nt_test_name": "",
}


def _ensure_widget_defaults() -> None:
    for key, val in WIDGET_DEFAULTS.items():
        st.session_state.setdefault(key, val)


def _set_widgets(mapping: dict[str, object]) -> None:
    for key, val in mapping.items():
        st.session_state[key] = val


page_header(
    "New test",
    "Describe the problem and your idea, pick brands, then start.",
)

library = cached_library()
brands = list(library.roster.brands)
problem_ids = [p for p in sorted(library.problems) if p != "talk_only_discovery"]
proposal_ids = sorted(library.proposals)
all_brand_ids = [b.id for b in brands]

_ensure_widget_defaults()
if "nt_brand_ids" not in st.session_state:
    st.session_state["nt_brand_ids"] = list(all_brand_ids)

# Prefill from "Run again"
prefill = st.session_state.pop("wizard_prefill", None)
if prefill:
    ids = (prefill.get("brands") or {}).get("ids") or []
    ids = [i for i in ids if i in set(all_brand_ids)] or list(all_brand_ids)
    _set_widgets(
        {
            "nt_test_name": next_fresh_experiment_name(str(prefill.get("name") or "new_test")),
            "nt_mode": (prefill.get("run") or {}).get("mode") or "dry-run",
            "nt_budget": float((prefill.get("run") or {}).get("budget_usd") or 0.5),
            "nt_problem_template": prefill.get("problem")
            if prefill.get("problem") in problem_ids
            else "",
            "nt_idea_template": prefill.get("proposal")
            if prefill.get("proposal") in proposal_ids
            else "",
        }
    )
    st.session_state["nt_brand_ids"] = ids
    # Expand templates into fields
    if st.session_state["nt_problem_template"] in library.problems:
        spec = library.problems[st.session_state["nt_problem_template"]]
        _set_widgets(
            {
                "nt_problem_title": spec.title,
                "nt_how_shows": spec.summary or "",
                "nt_how_measured": (spec.interview_focus or "").strip(),
                "nt_who": "",
                "nt_demo": "Fill-rate dashboard" if spec.pack else "No demo",
            }
        )
    if st.session_state["nt_idea_template"] in library.proposals:
        prop = library.proposals[st.session_state["nt_idea_template"]]
        _set_widgets(
            {
                "nt_idea_title": prop.title,
                "nt_pitch": prop.pitch or prop.summary or "",
                "nt_does": prop.summary or "",
                "nt_not": "\n".join(prop.explicitly_not_built or prop.not_included or []),
                "nt_asks": "\n".join(prop.asks or []) or DEFAULT_ASKS,
            }
        )

# ---------------------------------------------------------------------------
# Block 1 — Problem
# ---------------------------------------------------------------------------
st.markdown("### What problem are you testing?")
st.caption("Describe the ops pain the way a brand would feel it.")

prob_opts = [""] + problem_ids
picked_prob = st.selectbox(
    "Start from a saved problem (optional)",
    options=prob_opts,
    format_func=lambda i: (library.problems[i].title if i else "— Start blank —"),
    key="nt_problem_template",
)
if picked_prob != st.session_state.get("_applied_problem_template"):
    st.session_state["_applied_problem_template"] = picked_prob
    if picked_prob and picked_prob in library.problems:
        spec = library.problems[picked_prob]
        _set_widgets(
            {
                "nt_problem_title": spec.title,
                "nt_who": "",
                "nt_how_shows": spec.summary or "",
                "nt_how_measured": (spec.interview_focus or "").strip(),
                "nt_demo": "Fill-rate dashboard" if spec.pack else "No demo",
            }
        )
        st.rerun()

c1, c2 = st.columns(2)
c1.text_input("Problem in one line", key="nt_problem_title")
c2.text_input("Who feels it", key="nt_who", placeholder="Ops lead, warehouse manager…")
st.text_area("How it shows up", key="nt_how_shows", height=90)
st.text_area("How they'd measure it", key="nt_how_measured", height=70)

if st.button("Tidy this up", key="tidy_problem"):
    notes = "\n".join(
        x
        for x in (
            st.session_state.get("nt_problem_title"),
            st.session_state.get("nt_who"),
            st.session_state.get("nt_how_shows"),
            st.session_state.get("nt_how_measured"),
        )
        if x
    )
    tidied = tidy_problem(notes)
    if tidied:
        _set_widgets(
            {
                k: v
                for k, v in {
                    "nt_problem_title": tidied.get("title"),
                    "nt_who": tidied.get("who_feels_it"),
                    "nt_how_shows": tidied.get("how_it_shows"),
                    "nt_how_measured": tidied.get("how_measured"),
                }.items()
                if v
            }
        )
        st.rerun()
    else:
        st.warning("Nothing to tidy yet — add a few notes first.")

st.divider()

# ---------------------------------------------------------------------------
# Block 2 — Idea
# ---------------------------------------------------------------------------
st.markdown("### What's your idea?")
st.caption("What you'd offer them. Brands only hear what you write here.")

idea_opts = [""] + proposal_ids
picked_idea = st.selectbox(
    "Start from a saved idea (optional)",
    options=idea_opts,
    format_func=lambda i: (library.proposals[i].title if i else "— Start blank —"),
    key="nt_idea_template",
)
if picked_idea != st.session_state.get("_applied_idea_template"):
    st.session_state["_applied_idea_template"] = picked_idea
    if picked_idea and picked_idea in library.proposals:
        prop = library.proposals[picked_idea]
        _set_widgets(
            {
                "nt_idea_title": prop.title,
                "nt_pitch": prop.pitch or prop.summary or "",
                "nt_does": prop.summary or "",
                "nt_not": "\n".join(prop.explicitly_not_built or prop.not_included or []),
                "nt_asks": "\n".join(prop.asks or []) or DEFAULT_ASKS,
            }
        )
        st.rerun()

st.text_input("Idea name", key="nt_idea_title")
st.text_area("Your pitch", key="nt_pitch", height=110, help="Brands hear this.")
c3, c4 = st.columns(2)
c3.text_area("What it does", key="nt_does", height=90)
c4.text_area("What it does not do", key="nt_not", height=90)
st.text_area("Questions you want answered", key="nt_asks", height=90)

if st.button("Tidy this up", key="tidy_idea"):
    notes = "\n".join(
        x
        for x in (
            st.session_state.get("nt_idea_title"),
            st.session_state.get("nt_pitch"),
            st.session_state.get("nt_does"),
            st.session_state.get("nt_not"),
            st.session_state.get("nt_asks"),
        )
        if x
    )
    tidied = tidy_idea(notes)
    if tidied:
        _set_widgets(
            {
                k: v
                for k, v in {
                    "nt_idea_title": tidied.get("title"),
                    "nt_pitch": tidied.get("pitch"),
                    "nt_does": tidied.get("what_it_does"),
                    "nt_not": tidied.get("not_included"),
                    "nt_asks": tidied.get("asks"),
                }.items()
                if v
            }
        )
        st.rerun()
    else:
        st.warning("Nothing to tidy yet — add a few notes first.")

st.divider()

# ---------------------------------------------------------------------------
# Block 3 — Demo
# ---------------------------------------------------------------------------
st.markdown("### Show them a demo?")
st.caption("Brands see your dashboard running on their own numbers.")
st.radio(
    "Demo",
    ["No demo", "Fill-rate dashboard"],
    horizontal=True,
    key="nt_demo",
    label_visibility="collapsed",
)

st.divider()

# ---------------------------------------------------------------------------
# Block 4 — Brands
# ---------------------------------------------------------------------------
st.markdown("### Which brands should we ask?")
st.caption(
    "30 fictional D2C brands: India and the US (6 each), the Gulf (6), Europe (6) and Asia-Pacific (6)."
)

countries = sorted({b.identity.country for b in brands})
industries = sorted({b.identity.industry for b in brands})
regions = sorted({b.identity.region for b in brands})

f1, f2, f3 = st.columns(3)
sel_countries = f1.multiselect("Country", countries, default=[], key="nt_country")
sel_industries = f2.multiselect("Industry", industries, default=[], key="nt_industry")
sel_regions = f3.multiselect("Region", regions, default=[], key="nt_region")

filtered = brands
if sel_countries:
    filtered = [b for b in filtered if b.identity.country in sel_countries]
if sel_industries:
    filtered = [b for b in filtered if b.identity.industry in sel_industries]
if sel_regions:
    filtered = [b for b in filtered if b.identity.region in sel_regions]
filter_ids = {b.id for b in filtered}
filter_key = (tuple(sel_countries), tuple(sel_industries), tuple(sel_regions))

# Prune selection only when filters change — mutating widget state every
# run can put Streamlit into a rerun loop and freeze the UI.
if st.session_state.get("_nt_filter_key") != filter_key:
    st.session_state["_nt_filter_key"] = filter_key
    pruned = [i for i in (st.session_state.get("nt_brand_ids") or []) if i in filter_ids]
    st.session_state["nt_brand_ids"] = pruned or [b.id for b in filtered]

selected_count = len(
    [i for i in (st.session_state.get("nt_brand_ids") or []) if i in filter_ids]
)
with st.expander(
    f"Pick brands ({selected_count} selected of {len(filtered)} shown)",
    expanded=False,
):
    labels = {
        b.id: f"{b.identity.name} · {b.identity.country} · {b.identity.industry}"
        for b in filtered
    }
    st.multiselect(
        "Brand panel",
        options=[b.id for b in filtered],
        format_func=lambda i: labels.get(i, i),
        key="nt_brand_ids",
        label_visibility="collapsed",
    )
    b1, b2 = st.columns(2)
    if b1.button("Select all shown", key="nt_select_all"):
        st.session_state["nt_brand_ids"] = [b.id for b in filtered]
        st.rerun()
    if b2.button("Clear selection", key="nt_clear_brands"):
        st.session_state["nt_brand_ids"] = []
        st.rerun()

draft_brands = [
    i for i in (st.session_state.get("nt_brand_ids") or []) if i in filter_ids
]
st.info(f"**{len(draft_brands)} brands** in this test")

st.divider()

# ---------------------------------------------------------------------------
# Block 5 — Practice or real
# ---------------------------------------------------------------------------
st.markdown("### Practice or real?")
st.radio(
    "Mode",
    ["dry-run", "live"],
    format_func=lambda m: "Practice (free, scripted replies, checks the setup)"
    if m == "dry-run"
    else "Real (AI brands)",
    key="nt_mode",
    label_visibility="collapsed",
)
mode = st.session_state["nt_mode"]
if mode == "live":
    st.number_input(
        "Budget cap (USD)",
        min_value=0.1,
        max_value=50.0,
        step=0.1,
        key="nt_budget",
    )

include_demo = st.session_state.get("nt_demo") == "Fill-rate dashboard"
stages = ["context", "pitch", "qa"]
if include_demo:
    stages.append("demo")
    stages.append("change_round")
stages.append("close")

draft_cfg = {
    "brands": {"ids": draft_brands},
    "conversation": {"stages": stages, "demo": include_demo, "change_rounds": 1, "qa_turns": 2},
    "run": {
        "mode": mode,
        "budget_usd": float(st.session_state.get("nt_budget") or 0.5),
    },
}
st.caption(estimate_cost(draft_cfg))
if mode == "live" and not api_key_present():
    st.error("Real mode needs a valid OPENAI_API_KEY in lab/.env.")

idea_title = (
    (st.session_state.get("nt_idea_title") or st.session_state.get("nt_pitch") or "Untitled idea")
    .strip()
    .splitlines()[0]
)
suggested = auto_test_name(idea_title, len(draft_brands))
# Seed once — rewriting the widget key every run freezes Streamlit.
if not st.session_state.get("_nt_name_seeded"):
    st.session_state["nt_test_name"] = suggested
    st.session_state["_nt_name_seeded"] = True
st.text_input(
    "Test name",
    key="nt_test_name",
    help="Generated from your idea and date — edit freely.",
)
if st.button("Reset name from idea", key="nt_reset_name"):
    st.session_state["nt_test_name"] = suggested
    st.rerun()

problem_ok = bool(
    (st.session_state.get("nt_problem_title") or "").strip()
    or (st.session_state.get("nt_how_shows") or "").strip()
)
idea_ok = bool(
    (st.session_state.get("nt_pitch") or "").strip()
    or (st.session_state.get("nt_idea_title") or "").strip()
)
ready = problem_ok and idea_ok and bool(draft_brands)

if st.button(
    "Start test",
    type="primary",
    disabled=not ready or (mode == "live" and not api_key_present()),
):
    talk_only = not include_demo
    problem_id = write_problem_yaml(
        {
            "title": st.session_state.get("nt_problem_title") or "Problem",
            "one_liner": st.session_state.get("nt_problem_title"),
            "who_feels_it": st.session_state.get("nt_who"),
            "how_it_shows": st.session_state.get("nt_how_shows"),
            "how_measured": st.session_state.get("nt_how_measured"),
            "talk_only": talk_only,
            "pack": None if talk_only else "fill_rate",
        },
        base_id=st.session_state.get("nt_problem_template")
        or ("talk_only_discovery" if talk_only else "fill_rate_otif"),
    )
    proposal_id = write_proposal_yaml(
        {
            "title": st.session_state.get("nt_idea_title") or idea_title,
            "pitch": st.session_state.get("nt_pitch") or idea_title,
            "what_it_does": st.session_state.get("nt_does"),
            "summary": st.session_state.get("nt_does") or st.session_state.get("nt_pitch"),
            "not_included": st.session_state.get("nt_not"),
            "asks": st.session_state.get("nt_asks"),
        },
        problem_id=problem_id,
        base_id=st.session_state.get("nt_idea_template") or "lean_action_engine_v1",
    )
    display_name = (st.session_state.get("nt_test_name") or suggested).strip() or suggested
    slug = next_fresh_experiment_name(slugify(display_name))
    cfg = {
        "name": slug,
        "display_name": display_name,
        "brands": {"ids": list(draft_brands)},
        "problem": problem_id,
        "proposal": proposal_id,
        "conversation": {
            "qa_turns": 2,
            "roles": ["Operations Lead", "Finance Lead"],
            "demo": include_demo,
            "change_rounds": 1 if include_demo else 0,
            "close": "commitment",
            "stages": stages,
        },
        "run": {
            "mode": mode,
            "budget_usd": float(st.session_state.get("nt_budget") or 0.5),
            "brand_model": "gpt-4o-mini",
            "interviewer_model": "gpt-5-mini",
            "seed": 42,
            "repeats": 1,
            "max_parallel": min(5, max(1, len(draft_brands))),
        },
    }
    path = write_experiment_yaml(cfg, as_new_version=True)
    start_job(
        "lab_v2",
        {
            "experiment_path": str(path),
            "mode": mode,
            "brands": len(draft_brands),
            "friendly_summary": display_name,
            "notes": "Started from New test",
        },
        requested_by="webapp",
    )
    st.session_state["selected_run_hint"] = path.parent.name
    clear_run_cache()
    st.success(f"Started **{display_name}**.")
    st.switch_page("views/tests.py")
elif not ready:
    st.caption("Add a problem, an idea, and at least one brand to start.")
