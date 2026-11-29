"""Ask for a feature — teammate-friendly capability request form."""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

WEBAPP = Path(__file__).resolve().parents[1]
LAB = WEBAPP.parent
for p in (LAB, WEBAPP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from capability_requests import (  # noqa: E402
    PROBLEM_FAMILIES,
    STATUSES,
    create_request,
    list_requests,
    update_status,
)
from labels import status_label  # noqa: E402
from ui_common import is_host, page_setup  # noqa: E402

st.set_page_config(page_title="Ask for a feature · FyBud Lab", layout="wide")
page_setup(
    "Ask for a feature to test",
    "Describe what the product should do. The host builds it in Cursor, then you re-test.",
)

with st.form("feature_form"):
    what = st.text_area(
        "What should the product do?",
        height=100,
        placeholder="e.g. Show expiry-risk SKUs with a clear next check for Ops",
    )
    which = st.text_input(
        "Which brands or problem does it help?",
        placeholder="e.g. Middle East snacks brands / expiry planning",
    )
    why = st.text_area("Why does it matter?", height=80)
    good = st.text_area(
        "Example of what good looks like (optional)",
        height=80,
        placeholder="Success looks like…",
    )
    name = st.text_input("Your name", value="teammate")
    submitted = st.form_submit_button("Submit request", type="primary")
    if submitted:
        if not (what or "").strip():
            st.error("Please say what the product should do.")
        else:
            # Infer problem family from free text when possible
            family = "other (new — needs factory build)"
            low = (which + " " + what).lower()
            for f in PROBLEM_FAMILIES:
                if f != "other (new — needs factory build)" and f in low:
                    family = f
                    break
            title = (what.strip().split("\n")[0])[:80]
            req = create_request(
                title=title,
                requester=name or "teammate",
                problem_family=family,
                brand_scope=which.strip(),
                success_rubric=good.strip() or why.strip(),
                in_scope=what.strip(),
                out_of_scope="No tickets, no ERP writeback, unless host expands scope.",
                notes=why.strip(),
            )
            st.success("Request filed — status: Waiting for build.")
            st.caption(f"Reference: {req['id']}")

st.divider()
st.subheader("Requests")
reqs = list_requests()
if not reqs:
    st.caption("No feature requests yet.")
else:
    for req in reqs:
        label = status_label(req.get("status", "open"))
        with st.expander(f"{label} · {req.get('title')} · {req.get('requester')}"):
            st.write("**What:**", req.get("in_scope") or req.get("title"))
            st.write("**Who/where:**", req.get("brand_scope") or "Not specified")
            st.write("**Why:**", req.get("notes") or "Not specified")
            st.write("**Good looks like:**", req.get("success_rubric") or "Not specified")
            if req.get("status") == "ready_to_eval":
                if st.button("Test it now", key=f"test_{req['id']}"):
                    st.session_state["feature_request_note"] = (
                        f"Feature request {req['id']}: {req.get('title')}"
                    )
                    st.session_state["preset_override"] = "demo"
                    st.switch_page("pages/3_Run_a_test.py")
            if is_host():
                new_status = st.selectbox(
                    "Update status",
                    STATUSES,
                    index=STATUSES.index(req.get("status", "open"))
                    if req.get("status") in STATUSES
                    else 0,
                    key=f"st_{req['id']}",
                    format_func=status_label,
                )
                if st.button("Save status", key=f"save_{req['id']}"):
                    update_status(req["id"], new_status)
                    st.rerun()
                st.caption(f"Cursor brief: lab/capability_requests/{req['id']}.md")
