# FyBud Fill Rate POC — AI Lab

Multi-agent simulation: **30 growth-stage D2C brand agents** interview their operating profile, get **brand-specific synthetic data** (CrunchCo is schema reference only), then negotiate fill-rate product needs with a **FyBud agent**. A **Brand App Factory** builds thin per-brand apps from a shared kit.

## Quick start (Windows PowerShell)

```powershell
cd "d:\FiberAI\Fill Rate POC\lab"
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python calibrate_brands.py
python run_experiment.py --mode dry-run --brands 3 --profile-rounds 4 --rounds 4 --dual-brand-agents
python consultant.py --run-dir runs\<latest_folder>
python generate_brand_apps.py --all-with-manifests
streamlit run dashboard.py
```

**All brands in one UI** (dropdown switcher):

```powershell
streamlit run ..\apps\brand_hub.py
```

Optional single-brand apps still exist under `apps/Bxx_*/app.py` if you want them isolated.

## Live OpenAI mode

```powershell
Copy-Item .env.example .env
# set OPENAI_API_KEY; optionally BRAND_MODEL / FYBUD_MODEL
python run_experiment.py --mode live --brands 2 --profile-rounds 4 --rounds 4 --dual-brand-agents --budget-usd 3
```

Then scale to `--brands 30 --budget-usd 25` after inspecting the 2-brand pilot.

## Team Lab webapp (recommended)

Teammate-friendly UI (Verdict, Brand feedback, preset tests, feature requests). Host on LAN:

```powershell
cd lab
.\serve_webapp.ps1
```

Share `http://<your-LAN-IP>:8501`. Sidebar **View as: Teammate | Host**. See `lab/TEAMMATE_RUNBOOK.md`.  
**Not Vercel** — long-running Python + Streamlit + disk under `lab/runs/`.

## Layout

| Path | Role |
| --- | --- |
| `lab/` | Agent orchestration, consultant, factory |
| `lab/data/crunchco_reference/` | **Reference only** — schema / RCA patterns |
| `brands/<id>_<name>/` | `operating_profile.json`, `data/`, `manifest.json` |
| `apps/<id>_<name>/` | Thin Streamlit shells |
| `packages/fillrate_kit/` | Shared KPI / RCA helpers |

## Phases

1. **Phase A** — FyBud interviews brand (channels, fill vs OTIF, ARR band, pains)
2. **Synthetic generator** — profile → brand-owned Level-2-lite CSVs
3. **Phase B** — product discovery; shared backlog evolves
4. **Consultant** — Brand Build Score → Tier A/B/C + manifests
5. **Factory** — generate all apps with manifests
