"""Experiments — list, live progress, transcripts, follow-up, verdict, zip."""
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

from experiment_io import (  # noqa: E402
    append_followup,
    list_runs,
    load_run,
    read_experiment_dict,
    stage_label,
    zip_transcripts,
)
from jobs import list_jobs, refresh_job  # noqa: E402
from labels import job_state_label, mode_label  # noqa: E402
from ui_common import (  # noqa: E402
    is_host,
    page_setup,
    synthetic_caveat,
    technical_detail,
)

st.set_page_config(page_title="Experiments · FyBud Lab", layout="wide")
page_setup(
    "Experiments",
    "Open a run for live progress, brand transcripts, follow-ups, and downloads.",
)

# Refresh background jobs
jobs = [refresh_job(j) for j in list_jobs() if j.get("kind") == "lab_v2"]
runs = list_runs()

left, right = st.columns([1, 2])

with left:
    st.subheader("Runs")
    if st.button("Refresh"):
        st.rerun()
    if not runs and not jobs:
        st.info("No experiments yet.")
        st.page_link("pages/1_New_experiment.py", label="Start a new experiment")
    options = []
    for r in runs:
        label = f"{r['experiment_id']} · {r['run_id']}"
        options.append(("run", r["run_dir"], label, r))
    for j in jobs:
        if j.get("state") == "running":
            options.insert(
                0,
                ("job", j["id"], f"Running · {j.get('friendly_summary') or j['id']}", j),
            )
    if options:
        labels = [o[2] for o in options]
        default = 0
        hint = st.session_state.get("selected_run_hint")
        if hint:
            for i, o in enumerate(options):
                if hint in o[2]:
                    default = i
                    break
        choice = st.radio("Select", range(len(options)), format_func=lambda i: labels[i], index=default)
        kind, key, _label, payload = options[choice]
    else:
        kind = None
        payload = None

with right:
    if kind == "job":
        st.subheader("Live progress")
        st.write(job_state_label(payload.get("state") or "running"))
        st.write(payload.get("friendly_summary") or "")
        log_path = Path(payload.get("log_path") or "")
        if log_path.is_file():
            text = log_path.read_text(encoding="utf-8", errors="replace")
            # Teammate: show last stage-ish lines without paths
            lines = [ln for ln in text.splitlines() if ln.strip()]
            friendly = [
                ln
                for ln in lines[-40:]
                if not is_host() or True
            ]
            if is_host():
                st.code("\n".join(lines[-80:]) or "(no log yet)")
            else:
                shown = []
                for ln in friendly[-30:]:
                    if "stage=" in ln or "done " in ln or "Run " in ln or "FAILED" in ln:
                        shown.append(ln.split("\\")[-1] if "\\" in ln else ln)
                st.text("\n".join(shown) or "Starting…")
        st.caption("This page refreshes when you click Refresh.")

    elif kind == "run" and payload:
        run_dir = payload["run_dir"]
        data = load_run(run_dir)
        meta = data["meta"]
        exp_cfg = meta.get("experiment") or {}
        st.subheader(meta.get("run_id") or run_dir.name)
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("State", str(meta.get("state") or "—").replace("_", " ").title())
        m2.metric("Mode", mode_label((exp_cfg.get("run") or {}).get("mode") or ""))
        m3.metric("Brands", len(meta.get("brand_ids") or []))
        usd = data.get("usage", {}).get("usd")
        m4.metric("Spend", f"${usd:.4f}" if usd is not None else "—")

        # Primary action
        if st.button("Run again with changes", type="primary"):
            st.session_state["wizard_prefill"] = read_experiment_dict(
                Path(meta.get("experiment_path") or "")
            ) if meta.get("experiment_path") else dict(exp_cfg)
            if not st.session_state["wizard_prefill"].get("name"):
                st.session_state["wizard_prefill"] = dict(exp_cfg)
            st.session_state["wizard_step"] = 1
            st.switch_page("pages/1_New_experiment.py")

        # Progress from events
        stages_seen = []
        for e in data["events"]:
            s = e.get("stage")
            if s and s not in stages_seen:
                stages_seen.append(s)
        if stages_seen:
            st.markdown(
                "Progress: "
                + " → ".join(stage_label(s) for s in stages_seen)
            )

        # Verdict from close payloads
        st.markdown("#### Verdict")
        closes = data.get("closes") or []
        if not closes:
            # per-brand closes
            closes = [
                b["close"]
                for b in data["brands"].values()
                if b.get("close")
            ]
        if closes:
            # Soft summary without JSON for teammates — pilot_score leads.
            for c in closes:
                bid = c.get("brand_id") or "?"
                answers = c.get("answers") or c.get("responses") or {}
                if isinstance(answers, dict) and answers:
                    score = answers.get("pilot_score")
                    score_bit = f" · pilot score {score}/5" if score is not None else ""
                    st.markdown(f"**{bid}**{score_bit}")
                    for k, v in answers.items():
                        if k in ("raw_text", "pilot_score") or v in (None, ""):
                            continue
                        st.markdown(f"- {k}: {v}")
                    cr = c.get("change_round_score")
                    if cr is not None:
                        st.caption(f"Change-round score (separate): {cr}")
                elif c.get("commitment") is not None:
                    st.markdown(f"**{bid}** — commitment: {c.get('commitment')}")
                else:
                    st.markdown(f"**{bid}** — close recorded")
        else:
            st.caption("No close answers yet.")

        # Zip download
        zbytes = zip_transcripts(run_dir)
        st.download_button(
            "Download all transcripts (zip)",
            data=zbytes,
            file_name=f"{meta.get('run_id') or run_dir.name}_transcripts.zip",
            mime="application/zip",
        )

        # Per-brand tabs
        brand_ids = list(data["brands"].keys()) or list(meta.get("brand_ids") or [])
        if brand_ids:
            tabs = st.tabs(brand_ids)
            for tab, bid in zip(tabs, brand_ids):
                with tab:
                    b = data["brands"].get(bid) or {}
                    transcript = b.get("transcript") or ""
                    if transcript:
                        # Strip host-only raw path noise for teammates: show stage headings
                        st.markdown(transcript)
                    else:
                        # Live-ish: filter events for this brand
                        evs = [e for e in data["events"] if e.get("brand_id") == bid]
                        if not evs:
                            st.caption("No transcript yet.")
                        for e in evs:
                            if e.get("role") == "system" and not is_host():
                                # Keep talk-only / pack notes; hide paths
                                text = e.get("text") or ""
                                if "\\" in text or text.startswith("Pack data ready at"):
                                    continue
                            st.markdown(
                                f"**{stage_label(e.get('stage') or '')}** · "
                                f"{e.get('speaker') or ''}"
                            )
                            st.write(e.get("text") or "")
                    st.markdown("##### Ask this brand a follow-up")
                    q = st.text_area(
                        "Question",
                        key=f"fu_{bid}",
                        placeholder="What would you need to see before piloting?",
                    )
                    if st.button("Save follow-up", key=f"fu_btn_{bid}"):
                        if q.strip():
                            append_followup(
                                run_dir,
                                brand_id=bid,
                                question=q.strip(),
                                author="teammate",
                            )
                            st.success("Follow-up saved for the host.")
                        else:
                            st.warning("Write a question first.")
                    fus = [
                        f
                        for f in data.get("followups") or []
                        if f.get("brand_id") == bid
                    ]
                    for f in fus:
                        st.info(f.get("question") or "")

        if is_host():
            with technical_detail("Host: raw experiment.json"):
                st.code(json.dumps(meta, indent=2)[:4000])
    else:
        st.info("Pick a run on the left.")

synthetic_caveat()
