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
from lab.core.changes import (  # noqa: E402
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
        title = item.get("summary") or item.get("id")
        with st.expander(
            f"{title} · {item.get('brand_count', 0)} brands · {item.get('status', 'open')}"
        ):
            st.write("Brands: " + ", ".join(item.get("brand_ids") or []))
            for q in item.get("quotes") or []:
                st.markdown(f"> {q.get('quote') or ''}")
                st.caption(
                    f"{q.get('brand_id') or ''} — reaction: {q.get('reaction') or '—'}"
                )
            if is_host():
                status = st.selectbox(
                    "Decision",
                    ["open", "approve", "reject", "later"],
                    index=["open", "approve", "reject", "later"].index(
                        item.get("status") or "open"
                    ),
                    key=f"st_{item.get('id')}",
                )
                note = st.text_input("Host note", key=f"note_{item.get('id')}")
                if st.button("Save decision", key=f"save_{item.get('id')}"):
                    set_item_status(str(item.get("id")), status, host_note=note)
                    st.success("Saved")
                    st.rerun()
            else:
                st.caption(f"Status: {item.get('status') or 'open'}")

    if is_host():
        st.divider()
        st.subheader("Build approved changes")
        approved = [i for i in items if i.get("status") == "approve"]
        st.write(f"{len(approved)} approved")
        if st.button("Build approved changes", disabled=not approved):
            # Stub until prompt 6 builder lands
            st.warning(
                "Builder stub: Cursor CLI / Cloud Agents build lands in a later prompt. "
                "Approved items are saved on the review queue."
            )
            with technical_detail("Approved brief"):
                for a in approved:
                    st.markdown(f"- **{a.get('summary')}** ({a.get('brand_count')} brands)")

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
