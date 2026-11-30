"""Library — brands, mixes, problems, proposals; versioned edits; fact sheets."""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st
import yaml

WEBAPP = Path(__file__).resolve().parents[1]
LAB = WEBAPP.parent
REPO = LAB.parent
for p in (REPO, LAB, WEBAPP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from experiment_io import (  # noqa: E402
    LIBRARY,
    load_library_safe,
    save_library_yaml,
    snapshot_library_file,
    write_experiment_yaml,
)
from jobs import start_job  # noqa: E402
from ui_common import is_host, page_setup, synthetic_caveat, technical_detail  # noqa: E402

st.set_page_config(page_title="Library · FyBud Lab", layout="wide")
page_setup(
    "Library",
    "Browse brands, problems and proposals. Edits save as a new version — nothing is silently overwritten.",
)

library = load_library_safe()
tab_b, tab_m, tab_p, tab_pr, tab_f = st.tabs(
    ["Brands", "Mixes", "Problems", "Proposals", "Fact sheets"]
)

with tab_b:
    st.subheader("Brands")
    for b in library.roster.brands:
        with st.expander(f"{b.id} — {b.identity.name}"):
            st.write(
                f"{b.identity.industry} · {b.identity.country} ({b.identity.region}) · "
                f"{b.identity.arr_band_label}"
            )
            st.caption(b.persona.communication_style)
            if is_host():
                with technical_detail("Identity fields"):
                    st.write(
                        {
                            "currency": b.identity.currency,
                            "arr_local": b.identity.arr_local,
                            "constraint": b.persona.constraint,
                        }
                    )
            if st.button(f"Duplicate {b.id}", key=f"dup_brand_{b.id}"):
                # Snapshot roster; duplicate as YAML note under versions
                roster_path = LIBRARY / "brands" / "roster.yaml"
                snap = snapshot_library_file("brands", roster_path)
                dest = LIBRARY / "versions" / "brands" / f"{b.id}_duplicate.yaml"
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(
                    yaml.safe_dump(
                        {
                            "note": "Duplicate stub — paste into roster.yaml when ready",
                            "source": b.id,
                            "identity": b.identity.model_dump(),
                            "persona": b.persona.model_dump(),
                        },
                        sort_keys=False,
                        allow_unicode=True,
                    ),
                    encoding="utf-8",
                )
                st.success(
                    f"Duplicate stub saved"
                    + (f" (roster snapshotted)" if snap else "")
                )
                if is_host():
                    st.caption(str(dest))

with tab_m:
    st.subheader("Mixes")
    if not library.mixes:
        st.info("No mixes yet. Hosts can add YAML under library/mixes/.")
    for mid, mix in library.mixes.items():
        with st.expander(mid):
            st.write(", ".join(mix.brand_ids))
            path = LIBRARY / "mixes" / f"{mid}.yaml"
            if is_host() and path.is_file():
                text = st.text_area(
                    "Edit YAML",
                    value=path.read_text(encoding="utf-8"),
                    height=200,
                    key=f"mix_{mid}",
                )
                if st.button("Save new version", key=f"save_mix_{mid}"):
                    save_library_yaml("mixes", path, text)
                    st.success("Saved (previous copy kept under versions/).")
                    st.rerun()

with tab_p:
    st.subheader("Problems")
    for pid, spec in library.problems.items():
        with st.expander(f"{pid} — {spec.title}"):
            st.write(spec.one_liner or spec.summary)
            st.caption(
                "Pack: " + (spec.pack or "talk-only")
            )
            st.markdown("Slots needed: " + ", ".join(spec.slots_needed))
            path = LIBRARY / "problems" / f"{pid}.yaml"
            if st.button(f"Duplicate {pid}", key=f"dup_prob_{pid}"):
                if path.is_file():
                    dest = LIBRARY / "problems" / f"{pid}_copy.yaml"
                    i = 2
                    while dest.exists():
                        dest = LIBRARY / "problems" / f"{pid}_copy{i}.yaml"
                        i += 1
                    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                    raw["id"] = dest.stem
                    raw["title"] = f"{spec.title} (copy)"
                    dest.write_text(
                        yaml.safe_dump(raw, sort_keys=False, allow_unicode=True),
                        encoding="utf-8",
                    )
                    st.success(f"Created {dest.name}")
            if is_host() and path.is_file():
                text = st.text_area(
                    "Edit YAML",
                    value=path.read_text(encoding="utf-8"),
                    height=260,
                    key=f"prob_{pid}",
                )
                if st.button("Save new version", key=f"save_prob_{pid}"):
                    save_library_yaml("problems", path, text)
                    st.success("Saved (previous copy kept under versions/).")
                    st.rerun()

with tab_pr:
    st.subheader("Proposals")
    for pid, prop in library.proposals.items():
        with st.expander(f"{pid} — {prop.title}"):
            st.write(prop.summary or "")
            if prop.asks:
                for a in prop.asks:
                    st.markdown(f"- {a}")
            path = LIBRARY / "proposals" / f"{pid}.yaml"
            if st.button(f"Duplicate {pid}", key=f"dup_prop_{pid}"):
                if path.is_file():
                    dest = LIBRARY / "proposals" / f"{pid}_copy.yaml"
                    i = 2
                    while dest.exists():
                        dest = LIBRARY / "proposals" / f"{pid}_copy{i}.yaml"
                        i += 1
                    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                    raw["id"] = dest.stem
                    raw["title"] = f"{prop.title} (copy)"
                    dest.write_text(
                        yaml.safe_dump(raw, sort_keys=False, allow_unicode=True),
                        encoding="utf-8",
                    )
                    st.success(f"Created {dest.name}")
            if is_host() and path.is_file():
                text = st.text_area(
                    "Edit YAML",
                    value=path.read_text(encoding="utf-8"),
                    height=260,
                    key=f"prop_{pid}",
                )
                if st.button("Save new version", key=f"save_prop_{pid}"):
                    save_library_yaml("proposals", path, text)
                    st.success("Saved (previous copy kept under versions/).")
                    st.rerun()

with tab_f:
    st.subheader("Fact sheets")
    st.caption("Read-only for everyone. Hosts can queue a re-interview run.")
    sheets_dir = LIBRARY / "brands" / "fact_sheets"
    files = sorted(sheets_dir.glob("*.yaml")) if sheets_dir.is_dir() else []
    if not files:
        st.info("No fact sheets yet.")
    for path in files:
        with st.expander(path.stem):
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            slots = raw.get("slots") or {}
            # Teammate-friendly table, no raw JSON dump
            for k, v in slots.items():
                if v is None or v == "" or v == []:
                    continue
                st.markdown(f"**{k.replace('_', ' ')}** — {v}")
            if is_host():
                with technical_detail("Evidence"):
                    for k, v in (raw.get("evidence") or {}).items():
                        st.markdown(f"**{k}**: {v}")
                if st.button("Re-interview", key=f"reint_{path.stem}"):
                    # Queue a small dry-run context experiment for this brand
                    cfg = {
                        "name": f"reinterview_{path.stem}",
                        "brands": {"ids": [path.stem]},
                        "problem": "fill_rate_otif",
                        "proposal": "lean_action_engine_v1",
                        "conversation": {
                            "qa_turns": 0,
                            "roles": ["Operations Lead"],
                            "demo": False,
                            "change_rounds": 0,
                            "close": False,
                            "stages": ["context"],
                        },
                        "run": {
                            "mode": "live" if st.session_state.get("reint_live") else "dry-run",
                            "budget_usd": 1.0,
                            "brand_model": "gpt-4o-mini",
                            "interviewer_model": "gpt-5-mini",
                            "seed": 1,
                            "repeats": 1,
                            "max_parallel": 1,
                        },
                    }
                    # Host must clear locked sheet manually to force re-ask — we only
                    # start a run that will re-read the sheet; show guidance.
                    st.warning(
                        "Re-interview starts a context-only run. Locked slots stay "
                        "locked unless you clear them in the fact sheet first (host)."
                    )
                    exp_path = write_experiment_yaml(cfg, as_new_version=True)
                    start_job(
                        "lab_v2",
                        {
                            "experiment_path": str(exp_path),
                            "mode": cfg["run"]["mode"],
                            "brands": 1,
                            "friendly_summary": f"Re-interview {path.stem}",
                        },
                    )
                    st.success("Re-interview queued — see Experiments.")

synthetic_caveat()
