"""Changes — review queue, feature requests, demo app, host build stub."""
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

from capability_requests import (  # noqa: E402
    PROBLEM_FAMILIES,
    STATUSES,
    create_request,
    list_requests,
    update_status,
)
from labels import STATUS_LABELS  # noqa: E402
from lab.core.builder import CursorCliBuilder  # noqa: E402
from lab.core.changes import (  # noqa: E402
    item_run_labels,
    list_queue,
    merge_change_requests,
    set_item_status,
)
from lab.packs import get_pack  # noqa: E402
from ui_common import is_host, page_setup, synthetic_caveat, technical_detail  # noqa: E402

st.set_page_config(page_title="Changes · FyBud Lab", layout="wide")
page_setup(
    "Changes",
    "Review what brands asked for, file a feature request, and (hosts) approve builds.",
)

tab_q, tab_f, tab_a = st.tabs(["Review queue", "Feature request", "Demo app"])

with tab_q:
    st.subheader("Brand change requests")
    if st.button("Refresh merge from runs"):
        merge_change_requests(persist=True)
        st.rerun()
    items = list_queue()
    open_n = sum(1 for i in items if i.get("status") == "open")
    st.caption(f"{open_n} open · {len(items)} total")
    if not items:
        st.info("No change requests yet. Run an experiment with a change round.")
    for item in items:
        title = item.get("ask") or item.get("summary") or item.get("id")
        flat_title = " ".join(str(title).split())
        if len(flat_title) > 100:
            flat_title = flat_title[:99] + "…"
        count = int(item.get("brand_count") or 0)
        run_label = " · ".join(item_run_labels(item))
        kind = "Feature request" if item.get("type") == "feature_request" else ""
        title_bits = [
            flat_title,
            f"{count} brands asked",
            str(item.get("status") or "open"),
        ]
        if run_label:
            title_bits.append(run_label)
        if kind:
            title_bits.append(kind)
        with st.expander(" · ".join(title_bits)):
            if run_label:
                st.caption(run_label)
            if kind:
                st.caption("Saved as a feature request, not a presentation change.")
            st.write(f"{count} brands asked: " + ", ".join(item.get("brand_ids") or []))
            if item.get("ask"):
                st.markdown(f"**Ask:** {item.get('ask')}")
            scores = item.get("scores") or []
            if not scores:
                scores = [
                    {
                        "brand_id": q.get("brand_id"),
                        "score": q.get("change_round_score"),
                    }
                    for q in item.get("quotes") or []
                    if q.get("change_round_score") is not None
                ]
            if scores:
                st.write(
                    "Change-round scores: "
                    + ", ".join(
                        f"{s.get('brand_id') or 'brand'} {s.get('score')}" for s in scores
                    )
                )
            shown_desc = False
            for desc in item.get("descriptions") or []:
                if not isinstance(desc, dict):
                    continue
                sentence = desc.get("sentence") or ""
                if not sentence:
                    continue
                who = desc.get("brand_id") or ""
                label = desc.get("change") or "change"
                prefix = f"{who} — " if who else ""
                st.markdown(f"- **{prefix}{label}:** {sentence}")
                shown_desc = True
            for q in item.get("quotes") or []:
                if not shown_desc:
                    for desc in q.get("descriptions") or []:
                        if not isinstance(desc, dict):
                            continue
                        sentence = desc.get("sentence") or ""
                        if sentence:
                            st.markdown(
                                f"- **{q.get('brand_id') or ''} — {desc.get('change') or 'change'}:** {sentence}"
                            )
                    described = (q.get("described_change") or "").strip()
                    if described and not q.get("descriptions"):
                        st.markdown(f"- **{q.get('brand_id') or ''}:** {described}")
                ask_quote = q.get("ask") or q.get("quote")
                if ask_quote:
                    st.markdown(f"> {ask_quote}")
                score = q.get("change_round_score")
                score_bit = f" · change-round score {score}" if score is not None else ""
                when = str(q.get("run_date") or "").strip()
                how = str(q.get("mode") or "").strip()
                run_bit = " · ".join(part for part in (when, how) if part)
                run_prefix = f"{run_bit} — " if run_bit else ""
                st.caption(
                    f"{run_prefix}{q.get('brand_id') or ''} — reaction: {q.get('reaction') or '—'}{score_bit}"
                )
            if is_host():
                note = st.text_input("Host note", key=f"note_{item.get('id')}")
                approve, reject, later = st.columns(3)
                item_id = str(item.get("id"))
                if approve.button("Approve", key=f"approve_{item_id}"):
                    set_item_status(item_id, "approve", host_note=note)
                    st.success("Saved")
                    st.rerun()
                if reject.button("Reject", key=f"reject_{item_id}"):
                    set_item_status(item_id, "reject", host_note=note)
                    st.success("Saved")
                    st.rerun()
                if later.button("Later", key=f"later_{item_id}"):
                    set_item_status(item_id, "later", host_note=note)
                    st.success("Saved")
                    st.rerun()
            else:
                st.caption(f"Status: {item.get('status') or 'open'}")

    if is_host():
        st.divider()
        st.subheader("Build approved changes")
        approved = [
            i
            for i in items
            if i.get("status") == "approve" and (i.get("type") or "change") != "feature_request"
        ]
        st.write(f"{len(approved)} approved")
        if st.button("Build approved changes", disabled=not approved):
            with st.spinner("Building approved changes…"):
                result = CursorCliBuilder(pack="fill_rate").build(approved)
            if result.ok:
                st.success(result.message)
            elif result.rejected_paths or result.reverted:
                st.error(result.message)
            else:
                st.warning(result.message)
            if result.brief_path and result.brief_path.is_file():
                st.caption(str(result.brief_path))
                with technical_detail("Build brief"):
                    st.markdown(result.brief_path.read_text(encoding="utf-8"))

with tab_f:
    st.subheader("Ask for a feature")
    with st.form("feature_req"):
        title = st.text_input("Title")
        requester = st.text_input("Your name", value="teammate")
        family = st.selectbox("Problem family", PROBLEM_FAMILIES)
        scope = st.text_input("Brand scope", value="2–5 brands that match this pain")
        rubric = st.text_area("How we know it worked")
        in_scope = st.text_area("In scope")
        out_scope = st.text_area("Out of scope")
        notes = st.text_area("Notes", value="")
        submitted = st.form_submit_button("Submit request", type="primary")
    if submitted:
        if not title.strip():
            st.error("Title is required.")
        else:
            req = create_request(
                title=title,
                requester=requester,
                problem_family=family,
                brand_scope=scope,
                success_rubric=rubric,
                in_scope=in_scope,
                out_of_scope=out_scope,
                notes=notes,
            )
            st.success("Request filed.")
            if is_host():
                st.caption(req["id"])

    st.markdown("#### Existing requests")
    for req in list_requests()[:20]:
        label = STATUS_LABELS.get(req.get("status", ""), req.get("status", ""))
        with st.expander(f"{req.get('title')} · {label}"):
            st.write(req.get("success_rubric") or "")
            st.caption(f"Family: {req.get('problem_family')} · {req.get('requester')}")
            if is_host():
                new_st = st.selectbox(
                    "Status",
                    list(STATUSES),
                    index=list(STATUSES).index(req.get("status") or "open")
                    if (req.get("status") or "open") in STATUSES
                    else 0,
                    key=f"req_{req['id']}",
                )
                if st.button("Update", key=f"upd_{req['id']}"):
                    update_status(req["id"], new_st)
                    st.rerun()

with tab_a:
    st.subheader("Demo app")
    pack = get_pack("fill_rate")
    if pack is None:
        st.info("No fill_rate pack loaded.")
    else:
        app = pack.default_demo_app()
        st.write("Default demo for the fill-rate pack.")
        st.code("streamlit run lab/packs/fill_rate/default_app.py", language="bash")
        if is_host():
            st.caption(str(app))
        st.info(
            "Run the demo app separately, or open the hub shim: "
            "`streamlit run apps/brand_hub.py` from the repo root."
        )

synthetic_caveat()
