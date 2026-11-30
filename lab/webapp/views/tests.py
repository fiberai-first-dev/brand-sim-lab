"""Tests home + test results (docs/LAB_UX_REDESIGN.md)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import streamlit as st

WEBAPP = Path(__file__).resolve().parents[1]
LAB = WEBAPP.parent
REPO = LAB.parent
for p in (REPO, LAB, WEBAPP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from cache_helpers import cached_run_cards, clear_run_cache  # noqa: E402
from experiment_io import (  # noqa: E402
    append_followup,
    demo_snapshot_text,
    group_change_asks,
    list_runs,
    load_fact_sheet_plain,
    load_run,
    parse_transcript,
    read_experiment_dict,
    summarize_run,
    zip_transcripts,
)
from jobs import list_jobs, refresh_job  # noqa: E402
from labels import (  # noqa: E402
    field_label,
    friendly_date,
    job_state_label,
    mode_label,
    slot_label,
    stage_label,
)
from ui_common import page_header, synthetic_caveat  # noqa: E402


def _render_list() -> None:
    page_header("Tests", "Your idea tests — open one to see whether it landed.")
    top = st.columns([1, 1, 1])
    show_practice = top[0].checkbox("Show practice runs", value=False, key="show_practice")
    show_all = top[1].checkbox("Show all tests", value=False, key="show_all_tests")
    if top[2].button("Refresh", key="tests_refresh"):
        clear_run_cache()
        st.rerun()

    running = []
    for j in list_jobs():
        if j.get("kind") != "lab_v2":
            continue
        j = refresh_job(j)
        if j.get("state") == "running":
            running.append(j)

    for j in running:
        with st.container(border=True):
            st.markdown(f"**Running** · {j.get('friendly_summary') or 'Test'}")
            st.caption(job_state_label(j.get("state") or "running"))
            log_path = Path(j.get("log_path") or "")
            if log_path.is_file():
                lines = [
                    ln
                    for ln in log_path.read_text(encoding="utf-8", errors="replace").splitlines()
                    if ln.strip()
                ]
                st.text("\n".join(lines[-8:]) or "Starting…")

    cards = cached_run_cards()
    if not show_practice:
        cards = [c for c in cards if not c.get("is_practice")]
    total = len(cards)
    if not show_all:
        cards = cards[:15]

    if not cards and not running:
        st.info("No tests yet.")
        if st.button("Start a new test", type="primary"):
            st.switch_page("views/new_test.py")
        return

    if total > len(cards):
        st.caption(f"Showing {len(cards)} of {total} tests")

    for c in cards:
        with st.container(border=True):
            left, right = st.columns([4, 1])
            with left:
                st.markdown(f"**{c.get('display_name') or c['run_id']}**")
                bits = [
                    f"{c.get('brand_count') or 0} brands",
                    friendly_date(c.get("created_utc") or c["run_id"]),
                    mode_label(str(c.get("mode") or "")),
                    str(c.get("state") or "").replace("_", " "),
                ]
                st.caption(" · ".join(b for b in bits if b))
                st.write(c.get("summary") or "—")
            with right:
                if st.button("Open", key=f"open_{c['run_id']}", type="primary"):
                    st.session_state["selected_run_dir"] = c["run_dir"]
                    st.rerun()


def _render_results(run_dir: Path) -> None:
    data = load_run(run_dir)
    summary = summarize_run(data)
    meta = data["meta"]
    exp_cfg = meta.get("experiment") or {}

    if st.button("← All tests", key="back_tests"):
        st.session_state.pop("selected_run_dir", None)
        st.session_state.pop("conversation_brand", None)
        st.rerun()

    page_header(summary["display_name"], "Did your idea land — and why not?")
    synthetic_caveat()

    h1, h2, h3, h4 = st.columns(4)
    h1.metric("Would pilot (4–5)", f"{summary['pilots']} of {summary['total']}")
    commit = summary["commit"]
    h2.metric(
        "Will give time and data",
        f"{commit['yes']} yes · {commit['maybe']} maybe · {commit['no']} no",
    )
    price_bit = summary.get("price_range") or "—"
    if summary.get("price_median") is not None:
        price_bit = f"{price_bit} · median {summary['price_median']:g}"
    h3.metric("Price they'd accept", price_bit)
    h4.metric("Cost of this test", summary.get("cost") or "—")

    st.caption(
        f"{field_label('change_round_score')}: brands react to described tweaks, "
        "not built ones, so this runs high."
    )

    c_a, c_b = st.columns(2)
    with c_a:
        if st.button("Run again with changes"):
            path = meta.get("experiment_path")
            st.session_state["wizard_prefill"] = (
                read_experiment_dict(Path(path)) if path else dict(exp_cfg)
            )
            st.session_state.pop("selected_run_dir", None)
            st.switch_page("views/new_test.py")
    with c_b:
        zbytes = zip_transcripts(run_dir)
        st.download_button(
            "Download conversations",
            data=zbytes,
            file_name=f"{meta.get('run_id') or run_dir.name}_transcripts.zip",
            mime="application/zip",
        )

    st.markdown("### Why brands said no or maybe")
    objs = summary.get("top_objections") or []
    if not objs:
        st.caption("No objections recorded yet.")
    else:
        for g in objs[:8]:
            brands = ", ".join(g.get("brands") or [])
            st.markdown(f"**{g.get('quote') or '—'}**")
            st.caption(f"{g.get('count', 0)} · {brands}")

    st.markdown("### Brand by brand")
    rows = summary.get("brand_rows") or []
    sort_by = st.selectbox(
        "Sort by",
        ["Would pilot", "Country", "Industry", "Name"],
        key="brand_sort",
    )
    key_map = {
        "Would pilot": lambda r: (-(r.get("would_pilot") or 0), r.get("name") or ""),
        "Country": lambda r: (r.get("country") or "", r.get("name") or ""),
        "Industry": lambda r: (r.get("industry") or "", r.get("name") or ""),
        "Name": lambda r: (r.get("name") or ""),
    }
    rows = sorted(rows, key=key_map.get(sort_by, key_map["Name"]))

    for r in rows:
        cols = st.columns([2, 1, 1, 1, 1, 2, 1])
        cols[0].markdown(f"**{r.get('name')}**")
        cols[1].write(r.get("country") or "—")
        cols[2].write(r.get("industry") or "—")
        score = r.get("would_pilot")
        cols[3].write(f"{score}/5" if score is not None else "—")
        cols[4].write(r.get("commitment") or "—")
        cols[5].write(r.get("price") or "—")
        if cols[6].button("Read", key=f"read_{r['brand_id']}"):
            st.session_state["conversation_brand"] = r["brand_id"]
        obj = r.get("top_objection") or "—"
        if obj and obj != "—":
            st.caption(f"Top objection: {obj}")
        cr = r.get("change_round_score")
        if cr is not None:
            st.caption(f"{field_label('change_round_score')}: {cr}/5")

    brand_ids = [r["brand_id"] for r in rows]
    if brand_ids:
        st.markdown("### Conversation")
        brand_id = st.session_state.get("conversation_brand")
        pick = st.selectbox(
            "Brand",
            brand_ids,
            index=brand_ids.index(brand_id) if brand_id in brand_ids else 0,
            format_func=lambda i: next((x["name"] for x in rows if x["brand_id"] == i), i),
            key="conv_brand_pick",
        )
        st.session_state["conversation_brand"] = pick
        _render_conversation(run_dir, data, pick)

    st.markdown("### What brands asked for")
    asks = group_change_asks(data.get("change_requests") or [])
    if not asks:
        merged = []
        for bid, b in (data.get("brands") or {}).items():
            cr_path = Path(b["dir"]) / "change_requests.json"
            if not cr_path.is_file():
                continue
            try:
                raw = json.loads(cr_path.read_text(encoding="utf-8"))
            except ValueError:
                continue
            items = raw if isinstance(raw, list) else (raw.get("items") or [])
            for item in items:
                if isinstance(item, dict):
                    item = dict(item)
                    item.setdefault("brand_id", bid)
                    merged.append(item)
        asks = group_change_asks(merged)
    if not asks:
        st.caption("No tweak requests in this test.")
    else:
        for g in asks:
            with st.expander(f"{g['ask'][:120]} · {g['count']} brands"):
                st.write("Brands: " + ", ".join(g.get("brands") or []))
                st.caption("Approve and build from Admin.")


def _render_conversation(run_dir: Path, data: dict, brand_id: str) -> None:
    b = (data.get("brands") or {}).get(brand_id) or {}
    left, right = st.columns([2, 1])
    with left:
        turns = parse_transcript(b.get("transcript") or "")
        if not turns:
            for e in data.get("events") or []:
                if e.get("brand_id") != brand_id:
                    continue
                text = e.get("text") or ""
                if e.get("role") == "system" and ("\\" in text or text.startswith("Pack data")):
                    continue
                turns.append(
                    {
                        "stage": e.get("stage") or "",
                        "stage_label": stage_label(e.get("stage") or ""),
                        "speaker": e.get("speaker") or "",
                        "text": text,
                        "side": "fybud"
                        if (e.get("speaker") or "").startswith("FyBud")
                        else ("system" if e.get("role") == "system" else "brand"),
                    }
                )
        if not turns:
            st.caption("No conversation yet.")
        else:
            current_stage = None
            for t in turns:
                if t.get("side") == "system":
                    continue
                stage = t.get("stage_label") or stage_label(t.get("stage") or "")
                if stage != current_stage:
                    current_stage = stage
                    st.markdown(f"#### {stage}")
                role = "assistant" if t.get("side") == "fybud" else "user"
                with st.chat_message(role):
                    st.caption(t.get("speaker") or ("FyBud" if role == "assistant" else "Brand"))
                    st.write(t.get("text") or "")

        st.markdown("##### Ask this brand a follow-up")
        q = st.text_area(
            "Question",
            key=f"fu_{brand_id}",
            placeholder="What would you need before piloting?",
        )
        if st.button("Save follow-up", key=f"fu_btn_{brand_id}"):
            if q.strip():
                append_followup(run_dir, brand_id=brand_id, question=q.strip(), author="teammate")
                st.success("Follow-up saved.")
            else:
                st.warning("Write a question first.")
        for f in data.get("followups") or []:
            if f.get("brand_id") == brand_id:
                st.info(f.get("question") or "")

    with right:
        st.markdown("**What we know about this brand**")
        sheet = load_fact_sheet_plain(brand_id, run_dir)
        slots = sheet.get("slots") or {}
        evidence = sheet.get("evidence") or {}
        if not slots:
            st.caption("No facts saved yet.")
        for k, v in slots.items():
            if v in (None, "", []):
                continue
            st.markdown(f"**{slot_label(k)}** — {v}")
            if evidence.get(k):
                st.caption(f"“{evidence[k]}”")
        snap = demo_snapshot_text(run_dir, brand_id)
        if snap:
            st.markdown("**Demo they saw**")
            with st.expander("Snapshot", expanded=False):
                st.text(snap[:3000])


selected = st.session_state.get("selected_run_dir")
hint = st.session_state.pop("selected_run_hint", None)
if hint and not selected:
    for r in list_runs(limit=30):
        if hint in r.get("experiment_id", "") or hint in r.get("run_id", ""):
            st.session_state["selected_run_dir"] = str(r["run_dir"])
            selected = st.session_state["selected_run_dir"]
            clear_run_cache()
            break

if selected:
    path = Path(selected)
    if path.is_dir():
        _render_results(path)
    else:
        st.session_state.pop("selected_run_dir", None)
        _render_list()
else:
    _render_list()
