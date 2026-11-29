# Archived lab entry points (LAB v2)

Moved here from the working tree so the lab has one primary door:
`python -m lab run experiments/<id>/experiment.yaml` and the four-page webapp.

| Path | Was |
| --- | --- |
| `lab/run_lab.py` | Old CLI orchestrator |
| `lab/dashboard.py` / `dashboard_panel.py` | Old Streamlit dashboard |
| `lab/consultant.py` | Old consultant ticket flow |
| `lab/generate_brand_apps.py` | Generated thin `apps/Bxx_*/app.py` shells |
| `apps/Bxx_*/` | Per-brand Streamlit shells (use `apps/brand_hub.py` / pack default app) |
| `_review/` | Reference dumps |
| `webapp_pages/` | Pre-v2 Streamlit pages (Verdict, Brand feedback, Run a test, …) |

Do not delete without checking git history.
