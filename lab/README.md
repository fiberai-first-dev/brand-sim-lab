# FyBud AI Lab (local)

Teammate guide: [`TEAMMATE_RUNBOOK.md`](TEAMMATE_RUNBOOK.md) · knobs: [`experiment_config.example.yaml`](experiment_config.example.yaml)

## Lab webapp (host for the team)

```powershell
.\.venv\Scripts\Activate.ps1
.\serve_webapp.ps1
```

Opens a multi-page Streamlit app on **`0.0.0.0:8501`**. Share `http://<your-LAN-IP>:8501` with teammates.

Pages: Run experiment · Jobs · Results · Brand apps · Capability requests · Brands.

## Commands

```powershell
.\.venv\Scripts\Activate.ps1
python calibrate_brands.py
python run_experiment.py --mode dry-run --brands 30 --profile-rounds 3 --rounds 3 --dual-brand-agents
python consultant.py --run-dir runs\<folder>
python generate_brand_apps.py --all-with-manifests
streamlit run dashboard.py
```

All brand fill-rate apps in one window (dropdown):

```powershell
streamlit run ..\apps\brand_hub.py
```

Live (needs `OPENAI_API_KEY` in `.env`):

```powershell
python run_experiment.py --mode live --brands 2 --profile-rounds 4 --rounds 6 --dual-brand-agents --budget-usd 3
```

## Phase C re-eval (Lean Action Engine + UI journey)

Reuses a prior full run’s Phase A/B evidence; demos the Lean Owner & Action Recommendation Engine and asks each brand to textually simulate the Streamlit UI:

```powershell
python rerun_phase_c.py --from-run runs/20261108_120930_live_30brands --mode dry-run --brands 2
python rerun_phase_c.py --from-run runs/20261108_120930_live_30brands --mode live --brands 30 --budget-usd 20
```

Artifacts: `satisfaction/`, `ui_journeys/`, `lean_actions/`, `report.md`.

## Notes

- Phase A = operating-profile interview; Phase B = product discovery
- Phase C = demo + satisfaction loop (max 2 iters) then Streamlit UI journey
- Between Phase C iters: **UI/presentation adjustments only** (filters, tab order, card clarity, export, caveats) written to `brands/*/ui_config.json` — no new product features
- Synthetic data is **per brand** under `../brands/`
- `data/crunchco_reference/` is schema/RCA reference only
- Spec: `../docs/FyBud_Lean_Action_Engine_Build_Spec.md`
