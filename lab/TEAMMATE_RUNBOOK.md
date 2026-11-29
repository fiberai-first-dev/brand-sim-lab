# Teammate runbook — FyBud Fill Rate Lab

## Team webapp (recommended)

**Host** runs one process; teammates open a browser.

```powershell
cd lab
.\serve_webapp.ps1
```

Share: `http://<host-LAN-IP>:8501`

### Pages (Teammate view)

| Page | Purpose |
| --- | --- |
| **Start here** | What the lab is + latest verdict + quick actions |
| **Verdict** | X of Y would pilot, top asks, why brands said no |
| **Brand feedback** | Per-brand scorecards (liked / friction / must-haves) |
| **Run a test** | Presets: Quick check, Demo, Full re-test |
| **Ask for a feature** | Request new capability → host builds in Cursor |
| **Brand apps** | The product UI brands saw |
| **Brands** | Catalog of fictional D2C agents |

Switch sidebar **View as → Host** for models, spend, raw logs, Jobs, `.env` status.

### Capability → Cursor

1. Teammate files **Ask for a feature**
2. Host opens `lab/capability_requests/<id>.md` in Cursor and builds
3. Status → Ready to test → teammate hits **Test it now**

## Host needs

- This repo + `brands/` + prior `lab/runs/` for Phase C
- Python venv + `lab/requirements.txt`
- `lab/.env` with `OPENAI_API_KEY` for live presets
- Optional: `LAB_HOST_PIN` to gate Host view

## Not Vercel

Long-running Python + Streamlit + disk under `lab/runs/`. Use LAN webapp / VM / later Docker.
