"""Admin — review queue, templates, raw library, spend controls."""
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
from cache_helpers import cached_library  # noqa: E402
from experiment_io import (  # noqa: E402
    LIBRARY,
    list_runs,
    save_library_yaml,
)
from labels import STATUS_LABELS, status_label  # noqa: E402
from lab.core.builder import CursorCliBuilder  # noqa: E402
from lab.core.changes import (  # noqa: E402
    item_run_labels,
    list_queue,
    merge_change_requests,
    set_item_status,
)
from lab.packs import get_pack  # noqa: E402
from ui_common import page_header, require_admin, technical_detail  # noqa: E402

if not require_admin():
    st.stop()

page_header("Admin", "Approve asks, manage templates, and watch spend.")

tab_q, tab_f, tab_t, tab_r, tab_s = st.tabs(
    ["Review queue", "Feature requests", "Templates", "Raw library", "Models & spend"]
)

with tab_q:
    st.subheader("What brands asked for")
    if st.button("Refresh from tests"):
        merge_change_requests(persist=True)
        st.rerun()
    items = list_queue()
    open_n = sum(1 for i in items if i.get("status") == "open")
    st.caption(f"{open_n} waiting · {len(items)} total")
    if not items:
        st.info("No change requests yet.")
    for item in items:
        title = item.get("ask") or item.get("summary") or item.get("id")
        flat = " ".join(str(title).split())
        if len(flat) > 100:
            flat = flat[:99] + "…"
        count = int(item.get("brand_count") or 0)
        status = status_label(str(item.get("status") or "open"))
        with st.expander(f"{flat} · {count} brands · {status}"):
            runs = " · ".join(item_run_labels(item))
            if runs:
                st.caption(runs)
            st.write("Brands: " + ", ".join(item.get("brand_ids") or []))
            if item.get("ask"):
                st.markdown(f"**Ask:** {item.get('ask')}")
            for desc in item.get("descriptions") or []:
                if isinstance(desc, dict) and desc.get("sentence"):
                    who = desc.get("brand_id") or ""
                    st.markdown(f"- **{who} — {desc.get('change') or 'change'}:** {desc['sentence']}")
            for q in item.get("quotes") or []:
                ask_quote = q.get("ask") or q.get("quote")
                if ask_quote:
                    st.markdown(f"> {ask_quote}")
            note = st.text_input("Note", key=f"note_{item.get('id')}")
            a, r, later = st.columns(3)
            item_id = str(item.get("id"))
            if a.button("Approve", key=f"approve_{item_id}"):
                set_item_status(item_id, "approve", host_note=note)
                st.rerun()
            if r.button("Reject", key=f"reject_{item_id}"):
                set_item_status(item_id, "reject", host_note=note)
                st.rerun()
            if later.button("Later", key=f"later_{item_id}"):
                set_item_status(item_id, "later", host_note=note)
                st.rerun()

    st.divider()
    st.subheader("Build approved changes")
    approved = [
        i
        for i in items
        if i.get("status") == "approve" and (i.get("type") or "change") != "feature_request"
    ]
    st.write(f"{len(approved)} approved")
    if st.button("Build approved changes", disabled=not approved):
        with st.spinner("Building…"):
            result = CursorCliBuilder(pack="fill_rate").build(approved)
        if result.ok:
            st.success(result.message)
        else:
            st.warning(result.message)
        if result.brief_path and result.brief_path.is_file():
            with technical_detail("Build brief"):
                st.markdown(result.brief_path.read_text(encoding="utf-8"))

with tab_f:
    st.subheader("Feature requests")
    with st.form("feature_req"):
        title = st.text_input("Title")
        requester = st.text_input("Your name", value="host")
        family = st.selectbox("Problem family", PROBLEM_FAMILIES)
        scope = st.text_input("Brand scope", value="2–5 brands that match this pain")
        rubric = st.text_area("How we know it worked")
        in_scope = st.text_area("In scope")
        out_scope = st.text_area("Out of scope")
        notes = st.text_area("Notes", value="")
        submitted = st.form_submit_button("Submit", type="primary")
    if submitted:
        if not title.strip():
            st.error("Title is required.")
        else:
            create_request(
                title=title,
                requester=requester,
                problem_family=family,
                brand_scope=scope,
                success_rubric=rubric,
                in_scope=in_scope,
                out_of_scope=out_scope,
                notes=notes,
            )
            st.success("Filed.")
            st.rerun()

    for req in list_requests()[:30]:
        label = STATUS_LABELS.get(req.get("status", ""), req.get("status", ""))
        with st.expander(f"{req.get('title')} · {label}"):
            st.write(req.get("success_rubric") or "")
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

with tab_t:
    st.subheader("Saved problems and ideas")
    library = cached_library()
    st.markdown("#### Problems")
    for pid, spec in library.problems.items():
        with st.expander(spec.title):
            st.write(spec.one_liner or spec.summary)
            st.caption("Talk only, no demo" if not spec.pack else f"Demo pack: fill-rate")
            path = LIBRARY / "problems" / f"{pid}.yaml"
            if path.is_file():
                text = st.text_area("YAML", value=path.read_text(encoding="utf-8"), height=220, key=f"prob_{pid}")
                if st.button("Save new version", key=f"save_prob_{pid}"):
                    save_library_yaml("problems", path, text)
                    st.success("Saved.")
                    st.rerun()
    st.markdown("#### Ideas")
    for pid, prop in library.proposals.items():
        with st.expander(prop.title):
            st.write(prop.summary or prop.pitch or "")
            path = LIBRARY / "proposals" / f"{pid}.yaml"
            if path.is_file():
                text = st.text_area("YAML", value=path.read_text(encoding="utf-8"), height=220, key=f"prop_{pid}")
                if st.button("Save new version", key=f"save_prop_{pid}"):
                    save_library_yaml("proposals", path, text)
                    st.success("Saved.")
                    st.rerun()

with tab_r:
    st.subheader("Raw library files")
    library = cached_library()
    st.markdown("#### Mixes")
    if not library.mixes:
        st.caption("No mixes.")
    for mid, mix in library.mixes.items():
        with st.expander(mix.title or mid):
            st.write(", ".join(mix.brand_ids))
            path = LIBRARY / "mixes" / f"{mid}.yaml"
            if path.is_file():
                text = st.text_area("YAML", value=path.read_text(encoding="utf-8"), height=160, key=f"mix_{mid}")
                if st.button("Save new version", key=f"save_mix_{mid}"):
                    save_library_yaml("mixes", path, text)
                    st.success("Saved.")
                    st.rerun()
    st.markdown("#### Demo app")
    pack = get_pack("fill_rate")
    if pack:
        st.code("streamlit run lab/packs/fill_rate/default_app.py", language="bash")
    st.markdown("#### Roster")
    roster_path = LIBRARY / "brands" / "roster.yaml"
    if roster_path.is_file():
        with technical_detail("roster.yaml"):
            st.code(roster_path.read_text(encoding="utf-8")[:4000])

with tab_s:
    st.subheader("Models, budget caps, spend")
    import json

    runs = list_runs()
    live = [r for r in runs if not r.get("is_practice")]
    total_usd = 0.0
    rows = []
    for r in live[:50]:
        usage = {}
        usage_path = Path(r["run_dir"]) / "usage.json"
        if usage_path.is_file():
            try:
                usage = json.loads(usage_path.read_text(encoding="utf-8"))
            except ValueError:
                usage = {}
        if usage.get("usd") is not None:
            total_usd += float(usage["usd"])
        if len(rows) < 15:
            rows.append(
                {
                    "Test": r.get("display_name") or r["run_id"],
                    "Spend USD": usage.get("usd"),
                    "Calls": usage.get("calls"),
                }
            )
    st.metric("Spend on recent real tests", f"${total_usd:.2f}")
    st.caption("Default models for new tests: brand gpt-4o-mini · interviewer gpt-5-mini.")
    st.caption("Set LAB_HOST_PIN in lab/.env to lock this page.")
    if rows:
        st.dataframe(rows, use_container_width=True, hide_index=True)
