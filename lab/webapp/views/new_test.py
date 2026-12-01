"""New test — one page, idea first (docs/LAB_UX_REDESIGN.md)."""
from __future__ import annotations

import hashlib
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
    "nt_demo": "Fill-rate dashboard",
    "nt_mode": "dry-run",
    "nt_budget": 0.5,
    "nt_test_name": "",
}

PROBLEM_PROMPT_HINT = (
    "Write a short ops problem brief in ChatGPT or Claude, then download/save as "
    "`.md`. Cover: the pain in one line, who feels it, how it shows up day to day, "
    "and how they'd measure improvement."
)

IDEA_PROMPT_HINT = (
    "Draft your idea brief in ChatGPT or Claude, save as `.md`, and upload it here. "
    "Include: idea name, the pitch brands should hear, what it does / does not do, "
    "and the questions you want answered (pilot, price, data)."
)


def _ensure_widget_defaults() -> None:
    for key, val in WIDGET_DEFAULTS.items():
        st.session_state.setdefault(key, val)


def _set_widgets(mapping: dict[str, object]) -> None:
    """Assign widget keys. Call only before those widgets are instantiated."""
    for key, val in mapping.items():
        st.session_state[key] = val


def _queue_widgets(mapping: dict[str, object]) -> None:
    """Queue widget updates for the next run (safe after widgets exist)."""
    pending = dict(st.session_state.get("_nt_pending_widgets") or {})
    pending.update(mapping)
    st.session_state["_nt_pending_widgets"] = pending


def _decode_upload(uploaded) -> str:
    raw = uploaded.getvalue()
    for enc in ("utf-8", "utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _file_sig(uploaded) -> str:
    data = uploaded.getvalue()
    digest = hashlib.sha1(data).hexdigest()[:16]
    return f"{uploaded.name}:{len(data)}:{digest}"


def _ingest_markdown(
    *,
    uploaded,
    sig_key: str,
    md_key: str,
    name_key: str,
    summary_key: str,
    tidy_fn,
) -> None:
    if uploaded is None:
        return
    sig = _file_sig(uploaded)
    if st.session_state.get(sig_key) == sig and st.session_state.get(summary_key):
        return
    text = _decode_upload(uploaded).strip()
    st.session_state[sig_key] = sig
    st.session_state[md_key] = text
    st.session_state[name_key] = uploaded.name
    if not text:
        st.session_state[summary_key] = {}
        return
    with st.spinner("Summarising brief…"):
        st.session_state[summary_key] = tidy_fn(text) or {}


def _problem_summary_panel(summary: dict[str, str], filename: str | None) -> None:
    if not summary:
        st.caption("Upload a markdown brief to see a short summary here.")
        return
    if filename:
        st.caption(f"From `{filename}`")
    title = (summary.get("title") or summary.get("one_liner") or "Problem").strip()
    st.markdown(f"**{title}**")
    if summary.get("who_feels_it"):
        st.markdown(f"*Who:* {summary['who_feels_it']}")
    if summary.get("how_it_shows"):
        st.write(summary["how_it_shows"])
    if summary.get("how_measured"):
        st.caption(f"Measured by: {summary['how_measured']}")


def _idea_summary_panel(summary: dict[str, str], filename: str | None) -> None:
    if not summary:
        st.caption("Upload a markdown brief to see a short summary here.")
        return
    if filename:
        st.caption(f"From `{filename}`")
    title = (summary.get("title") or "Idea").strip()
    st.markdown(f"**{title}**")
    pitch = (summary.get("pitch") or "").strip()
    if pitch:
        preview = pitch if len(pitch) <= 320 else pitch[:317].rstrip() + "…"
        st.write(preview)
    if summary.get("what_it_does"):
        st.caption(f"Does: {summary['what_it_does']}")
    if summary.get("not_included"):
        st.caption(f"Not: {summary['not_included']}")


page_header(
    "New test",
    "Upload a problem brief and an idea brief, pick brands, then start.",
)

library = cached_library()
brands = list(library.roster.brands)
all_brand_ids = [b.id for b in brands]

_ensure_widget_defaults()
if "nt_brand_ids" not in st.session_state:
    st.session_state["nt_brand_ids"] = list(all_brand_ids)

# Apply queued updates before any keyed widgets are created this run.
pending = st.session_state.pop("_nt_pending_widgets", None)
if pending:
    _set_widgets(pending)

# Prefill from "Run again" — keep brands / mode / budget; briefs stay uploaded.
prefill = st.session_state.pop("wizard_prefill", None)
if prefill:
    ids = (prefill.get("brands") or {}).get("ids") or []
    ids = [i for i in ids if i in set(all_brand_ids)] or list(all_brand_ids)
    _set_widgets(
        {
            "nt_test_name": next_fresh_experiment_name(str(prefill.get("name") or "new_test")),
            "nt_mode": (prefill.get("run") or {}).get("mode") or "dry-run",
            "nt_budget": float((prefill.get("run") or {}).get("budget_usd") or 0.5),
        }
    )
    st.session_state["nt_brand_ids"] = ids
    st.session_state["_nt_name_seeded"] = True

# ---------------------------------------------------------------------------
# Block 1 — Problem (markdown upload)
# ---------------------------------------------------------------------------
st.markdown("### What problem are you testing?")
st.caption("Upload a markdown brief of the ops pain — don't fill a form.")

prob_left, prob_right = st.columns([1.15, 1], gap="large")
with prob_left:
    st.info(PROBLEM_PROMPT_HINT)
    problem_upload_key = f"nt_problem_upload_{st.session_state.get('_nt_problem_upload_v', 0)}"
    problem_file = st.file_uploader(
        "Problem markdown",
        type=["md", "markdown", "txt"],
        key=problem_upload_key,
        help="`.md` or `.txt` from ChatGPT / Claude / your notes.",
        label_visibility="collapsed",
    )
    _ingest_markdown(
        uploaded=problem_file,
        sig_key="_nt_problem_sig",
        md_key="nt_problem_md",
        name_key="nt_problem_filename",
        summary_key="nt_problem_summary",
        tidy_fn=tidy_problem,
    )
    if st.session_state.get("nt_problem_md") and st.button(
        "Clear problem", key="nt_clear_problem"
    ):
        for k in (
            "_nt_problem_sig",
            "nt_problem_md",
            "nt_problem_filename",
            "nt_problem_summary",
        ):
            st.session_state.pop(k, None)
        st.session_state["_nt_problem_upload_v"] = (
            int(st.session_state.get("_nt_problem_upload_v") or 0) + 1
        )
        st.rerun()
with prob_right:
    st.markdown("#### Summary")
    _problem_summary_panel(
        st.session_state.get("nt_problem_summary") or {},
        st.session_state.get("nt_problem_filename"),
    )

st.divider()

# ---------------------------------------------------------------------------
# Block 2 — Idea (markdown upload)
# ---------------------------------------------------------------------------
st.markdown("### What's your idea?")
st.caption(
    "Generate the brief in ChatGPT or Claude, save as markdown, then upload. "
    "Brands only hear what's in that brief."
)

idea_left, idea_right = st.columns([1.15, 1], gap="large")
with idea_left:
    st.info(IDEA_PROMPT_HINT)
    idea_upload_key = f"nt_idea_upload_{st.session_state.get('_nt_idea_upload_v', 0)}"
    idea_file = st.file_uploader(
        "Idea markdown",
        type=["md", "markdown", "txt"],
        key=idea_upload_key,
        help="`.md` or `.txt` drafted in ChatGPT / Claude.",
        label_visibility="collapsed",
    )
    _ingest_markdown(
        uploaded=idea_file,
        sig_key="_nt_idea_sig",
        md_key="nt_idea_md",
        name_key="nt_idea_filename",
        summary_key="nt_idea_summary",
        tidy_fn=tidy_idea,
    )
    if st.session_state.get("nt_idea_md") and st.button(
        "Clear idea", key="nt_clear_idea"
    ):
        for k in (
            "_nt_idea_sig",
            "nt_idea_md",
            "nt_idea_filename",
            "nt_idea_summary",
            "_nt_name_seeded",
        ):
            st.session_state.pop(k, None)
        st.session_state["_nt_idea_upload_v"] = (
            int(st.session_state.get("_nt_idea_upload_v") or 0) + 1
        )
        st.rerun()
with idea_right:
    st.markdown("#### Summary")
    _idea_summary_panel(
        st.session_state.get("nt_idea_summary") or {},
        st.session_state.get("nt_idea_filename"),
    )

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
        _queue_widgets({"nt_brand_ids": [b.id for b in filtered]})
        st.rerun()
    if b2.button("Clear selection", key="nt_clear_brands"):
        _queue_widgets({"nt_brand_ids": []})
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

problem_summary = st.session_state.get("nt_problem_summary") or {}
idea_summary = st.session_state.get("nt_idea_summary") or {}
problem_md = (st.session_state.get("nt_problem_md") or "").strip()
idea_md = (st.session_state.get("nt_idea_md") or "").strip()

idea_title = (
    idea_summary.get("title")
    or idea_summary.get("pitch")
    or (idea_md.splitlines()[0] if idea_md else "Untitled idea")
).strip().splitlines()[0]
suggested = auto_test_name(idea_title, len(draft_brands))
# Seed once — rewriting the widget key every run freezes Streamlit.
if idea_md and not st.session_state.get("_nt_name_seeded"):
    st.session_state["nt_test_name"] = suggested
    st.session_state["_nt_name_seeded"] = True
st.text_input(
    "Test name",
    key="nt_test_name",
    help="Generated from your idea and date — edit freely.",
)
if st.button("Reset name from idea", key="nt_reset_name"):
    _queue_widgets({"nt_test_name": suggested})
    st.rerun()

problem_ok = bool(problem_md and problem_summary)
idea_ok = bool(idea_md and idea_summary)
ready = problem_ok and idea_ok and bool(draft_brands)

if st.button(
    "Start test",
    type="primary",
    disabled=not ready or (mode == "live" and not api_key_present()),
):
    talk_only = not include_demo
    problem_title = (
        problem_summary.get("title")
        or problem_summary.get("one_liner")
        or "Problem"
    ).strip()
    problem_id = write_problem_yaml(
        {
            "title": problem_title,
            "one_liner": problem_summary.get("one_liner") or problem_title,
            "who_feels_it": problem_summary.get("who_feels_it"),
            # Full uploaded brief becomes the durable problem description.
            "how_it_shows": problem_md,
            "how_measured": problem_summary.get("how_measured"),
            "talk_only": talk_only,
            "pack": None if talk_only else "fill_rate",
        },
        base_id="talk_only_discovery" if talk_only else "fill_rate_otif",
    )

    # Brands hear the uploaded idea brief; tidy fields fill library metadata.
    proposal_id = write_proposal_yaml(
        {
            "title": idea_title,
            "pitch": idea_md,
            "what_it_does": idea_summary.get("what_it_does") or idea_summary.get("pitch") or idea_md,
            "summary": idea_summary.get("what_it_does") or idea_summary.get("pitch") or idea_md,
            "not_included": idea_summary.get("not_included") or "",
            "asks": idea_summary.get("asks") or DEFAULT_ASKS,
        },
        problem_id=problem_id,
        base_id="lean_action_engine_v1",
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
    st.caption("Upload a problem `.md`, an idea `.md`, and pick at least one brand to start.")
