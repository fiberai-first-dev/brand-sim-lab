"""UI panels shared by lab_console.py and the Lab webapp."""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from capability_requests import (
    PROBLEM_FAMILIES,
    STATUSES,
    create_request,
    list_requests,
    update_status,
)
from jobs import (
    api_key_present,
    list_jobs,
    list_prior_runs,
    refresh_job,
    start_job,
)
from run_experiment import load_brands

ROOT = Path(__file__).resolve().parent


def render_setup() -> bool:
    """Return whether live OpenAI key looks usable."""
    st.subheader("Lab status")
    env_ok = (ROOT / ".env").exists()
    key_ok = api_key_present() if env_ok else False
    runs = list_prior_runs()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric(".env present", "yes" if env_ok else "no")
    c2.metric("OpenAI key usable", "yes" if key_ok else "no / dry-run only")
    c3.metric("Prior runs", len(runs))
    c4.metric("Brands catalog", len(load_brands()))

    if not env_ok:
        st.warning("On the **host machine**, copy `lab/.env.example` → `lab/.env` and set `OPENAI_API_KEY`.")
    elif not key_ok:
        st.warning("`.env` exists but key looks missing/invalid — dry-run still works.")
    else:
        st.success("Live mode ready on this host.")

    st.markdown(
        """
**Teammates using this webapp** only need the URL (no local Python).  
**You (host)** keep the process running and the OpenAI key on the server.
        """
    )
    return key_ok


def render_run_experiment(key_ok: bool | None = None) -> None:
    if key_ok is None:
        key_ok = api_key_present() if (ROOT / ".env").exists() else False

    st.subheader("Launch experiment")
    kind = st.radio(
        "Experiment kind",
        ["phase_c", "full"],
        format_func=lambda k: (
            "Phase C only (reuse prior A/B — Lean Action + UI journey)"
            if k == "phase_c"
            else "Full A→B→C (interview + synthetic + discovery + satisfaction)"
        ),
    )
    mode = st.radio("Mode", ["dry-run", "live"], horizontal=True)
    if mode == "live" and not key_ok:
        st.error("Live mode needs a valid OPENAI_API_KEY in lab/.env on the host.")

    brands_catalog = load_brands()
    col_a, col_b = st.columns(2)
    with col_a:
        n_brands = st.slider("Number of brands", 1, min(30, len(brands_catalog)), 2)
        only = st.selectbox(
            "Or single brand",
            [None] + [b["id"] for b in brands_catalog],
            format_func=lambda x: "— all selected count —" if x is None else x,
        )
        sat_iters = st.slider("Satisfaction iters (UI-only loop)", 1, 5, 2)
        pass_score = st.slider("Pass score", 1, 5, 4)
    with col_b:
        budget = st.number_input("Budget USD (live)", min_value=0.5, max_value=100.0, value=5.0)
        brand_model = st.text_input("Brand model", value="gpt-4o-mini")
        fybud_model = st.text_input("FyBud model", value="gpt-5-mini")
        requester = st.text_input("Your name", value="teammate")

    from_run = None
    profile_rounds = 4
    rounds = 4
    dual = True
    if kind == "phase_c":
        run_options = list_prior_runs()
        default_idx = 0
        for i, p in enumerate(run_options):
            if "20261108_120930_live_30brands" in p.name:
                default_idx = i
                break
        if not run_options:
            st.error("No prior runs under lab/runs/. Need a full A/B run on the host first.")
        else:
            from_run = st.selectbox(
                "Reuse Phase A/B from",
                run_options,
                index=default_idx,
                format_func=lambda p: p.name,
            )
    else:
        profile_rounds = st.slider("Phase A interview rounds", 2, 12, 4)
        rounds = st.slider("Phase B discovery rounds", 2, 30, 4)
        dual = st.checkbox("Dual brand agents (Ops + Finance)", value=True)

    st.info(
        "Phase C iterations only change UI presentation (`ui_config.json`). "
        "New product capabilities → **Capability requests** page → Cursor build."
    )

    if st.button("Start experiment", type="primary", disabled=(mode == "live" and not key_ok)):
        opts = {
            "mode": mode,
            "brands": 1 if only else n_brands,
            "only": only,
            "satisfaction_iters": sat_iters,
            "pass_score": pass_score,
            "budget_usd": budget,
            "brand_model": brand_model,
            "fybud_model": fybud_model,
        }
        if kind == "phase_c":
            if from_run is None:
                st.error("Pick a from-run")
                return
            opts["from_run"] = str(from_run)
        else:
            opts["profile_rounds"] = profile_rounds
            opts["rounds"] = rounds
            opts["dual_brand_agents"] = dual
        try:
            job = start_job(kind, opts, requested_by=requester)
            st.success(f"Started job `{job['id']}` — open **Jobs** to watch logs.")
            st.session_state["last_job"] = job["id"]
        except Exception as e:  # noqa: BLE001
            st.exception(e)


def render_jobs() -> None:
    st.subheader("Background jobs")
    if st.button("Refresh status"):
        st.rerun()
    jobs = [refresh_job(j) for j in list_jobs()]
    if not jobs:
        st.info("No jobs yet. Launch one from **Run experiment**.")
        return
    for j in jobs[:20]:
        with st.expander(f"{j['id']} · {j.get('state')}", expanded=j.get("state") == "running"):
            st.json(
                {
                    k: j[k]
                    for k in ("kind", "state", "requested_by", "started_utc", "ended_utc", "cmd")
                    if k in j
                }
            )
            log_path = Path(j.get("log_path", ""))
            if log_path.exists():
                text = log_path.read_text(encoding="utf-8", errors="replace")
                st.text_area(
                    "Log (tail)",
                    "\n".join(text.splitlines()[-80:]),
                    height=240,
                    key=f"log_{j['id']}",
                )
            if j.get("state") in ("succeeded", "finished"):
                st.markdown("Inspect **Results** or **Brand apps**.")


def render_brands_catalog() -> None:
    st.subheader("Brand catalog (`lab/brands.json`)")
    brands = load_brands()
    families = sorted({b.get("seeded_problem_family", "") for b in brands})
    filt = st.multiselect("Filter by problem family", families, default=[])
    rows = []
    for b in brands:
        if filt and b.get("seeded_problem_family") not in filt:
            continue
        rows.append(
            {
                "id": b["id"],
                "name": b["name"],
                "country": b.get("country"),
                "industry": b.get("industry"),
                "problem_family": b.get("seeded_problem_family"),
                "primary_pain": b.get("primary_pain"),
                "channels": ", ".join(b.get("channels") or []),
            }
        )
    st.dataframe(rows, use_container_width=True)
    st.caption(
        "To change brand nature: edit `brands.json` on the host, or file a Capability request. "
        f"Families: {', '.join(PROBLEM_FAMILIES)}."
    )


def render_capability_requests() -> None:
    st.subheader("Request a new capability")
    st.markdown(
        "Use when you need **new product surface** (problem family, playbooks, modules, data). "
        "Host picks the request in Cursor, builds, then you re-run eval here."
    )
    with st.form("cap_form"):
        title = st.text_input("Title", placeholder="e.g. Expiry playbooks for Middle East brands")
        requester = st.text_input("Requester", value="teammate")
        family = st.selectbox("Problem family", PROBLEM_FAMILIES)
        brand_scope = st.text_input(
            "Brand scope", placeholder="e.g. B19–B25 / all ME brands / 2-brand pilot"
        )
        success = st.text_area(
            "Success rubric",
            placeholder="What must be true after build + Phase C re-eval?",
            height=100,
        )
        in_scope = st.text_area("In scope", height=100)
        out_scope = st.text_area("Out of scope", height=80, placeholder="No tickets, no ERP writeback, …")
        notes = st.text_area("Notes", height=60)
        submitted = st.form_submit_button("File request", type="primary")
        if submitted:
            if not title.strip():
                st.error("Title required")
            else:
                req = create_request(
                    title=title,
                    requester=requester,
                    problem_family=family,
                    brand_scope=brand_scope,
                    success_rubric=success,
                    in_scope=in_scope,
                    out_of_scope=out_scope,
                    notes=notes,
                )
                st.success(
                    f"Filed `{req['id']}`. Host: open `lab/capability_requests/{req['id']}.md` in Cursor."
                )

    st.divider()
    st.subheader("Queue")
    for req in list_requests():
        with st.expander(f"{req['status']} · {req['title']} ({req['id']})"):
            st.write(req)
            new_status = st.selectbox(
                "Update status",
                STATUSES,
                index=STATUSES.index(req.get("status", "open")) if req.get("status") in STATUSES else 0,
                key=f"st_{req['id']}",
            )
            if st.button("Save status", key=f"save_{req['id']}"):
                update_status(req["id"], new_status)
                st.rerun()
            st.code(f"lab/capability_requests/{req['id']}.md", language=None)


def render_hosting_help(host_hint: str = "") -> None:
    st.subheader("Host this webapp on your LAN")
    st.markdown(
        f"""
Share this URL with teammates (same Wi‑Fi / VPN as the host):

**`{host_hint or "http://<your-lan-ip>:8501"}`**

### On the host machine

```powershell
cd lab
.\\serve_webapp.ps1
```

Or:

```powershell
streamlit run webapp/Home.py --server.address 0.0.0.0 --server.port 8501
```

Allow inbound TCP **8501** in Windows Firewall if teammates cannot connect.

### Not Vercel

Long-running Python jobs + Streamlit + disk under `lab/runs/` do not fit Vercel serverless.
        """
    )
