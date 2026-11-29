"""Background experiment job helpers for Lab Console."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
JOBS_DIR = ROOT / "jobs"
JOBS_DIR.mkdir(exist_ok=True)


def list_prior_runs() -> list[Path]:
    runs = ROOT / "runs"
    if not runs.exists():
        return []
    return sorted(
        [p.parent for p in runs.glob("*/experiment.json")],
        key=lambda p: p.name,
        reverse=True,
    )


def list_jobs() -> list[dict]:
    jobs = []
    for f in sorted(JOBS_DIR.glob("*.json"), reverse=True):
        try:
            jobs.append(json.loads(f.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            continue
    return jobs


def job_path(job_id: str) -> Path:
    return JOBS_DIR / f"{job_id}.json"


def read_job(job_id: str) -> dict | None:
    p = job_path(job_id)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def write_job(job: dict) -> None:
    job_path(job["id"]).write_text(json.dumps(job, indent=2), encoding="utf-8")


def refresh_job(job: dict) -> dict:
    """Update status from process exit if still marked running."""
    if job.get("state") != "running":
        return job
    pid = job.get("pid")
    rc_file = Path(job.get("rc_path", ""))
    if rc_file.exists():
        try:
            rc = int(rc_file.read_text(encoding="utf-8").strip() or "1")
        except ValueError:
            rc = 1
        job["state"] = "succeeded" if rc == 0 else "failed"
        job["returncode"] = rc
        job["ended_utc"] = datetime.now(timezone.utc).isoformat()
        write_job(job)
        return job
    if not pid:
        return job
    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        job["state"] = "finished"
        job["ended_utc"] = datetime.now(timezone.utc).isoformat()
        write_job(job)
    return job


def build_command(kind: str, opts: dict) -> list[str]:
    py = sys.executable
    mode = opts.get("mode", "dry-run")
    brands = int(opts.get("brands", 2))
    only = opts.get("only") or None
    sat = int(opts.get("satisfaction_iters", 2))
    pass_score = int(opts.get("pass_score", 4))
    budget = float(opts.get("budget_usd", 5.0))
    brand_model = opts.get("brand_model") or None
    fybud_model = opts.get("fybud_model") or None

    if kind == "phase_c":
        from_run = opts.get("from_run")
        if not from_run:
            raise ValueError("from_run is required for Phase C re-eval")
        cmd = [
            py,
            str(ROOT / "rerun_phase_c.py"),
            "--from-run",
            str(from_run),
            "--mode",
            mode,
            "--brands",
            str(brands),
            "--satisfaction-iters",
            str(sat),
            "--pass-score",
            str(pass_score),
            "--budget-usd",
            str(budget),
        ]
    elif kind == "full":
        cmd = [
            py,
            str(ROOT / "run_experiment.py"),
            "--mode",
            mode,
            "--brands",
            str(brands),
            "--profile-rounds",
            str(int(opts.get("profile_rounds", 4))),
            "--rounds",
            str(int(opts.get("rounds", 4))),
            "--satisfaction-iters",
            str(sat),
            "--pass-score",
            str(pass_score),
            "--budget-usd",
            str(budget),
        ]
        if opts.get("dual_brand_agents", True):
            cmd.append("--dual-brand-agents")
    elif kind == "lab_v2":
        exp_path = opts.get("experiment_path")
        if not exp_path:
            raise ValueError("experiment_path is required for lab_v2 jobs")
        # Run from repo root so `python -m lab` resolves the package.
        # Flags live in experiment.yaml — do not append old CLI switches.
        return [py, "-m", "lab", "run", str(exp_path)]
    else:
        raise ValueError(f"Unknown job kind: {kind}")

    if only:
        cmd.extend(["--only", only])
    if brand_model:
        cmd.extend(["--brand-model", brand_model])
    if fybud_model:
        cmd.extend(["--fybud-model", fybud_model])
    return cmd


def start_job(kind: str, opts: dict, *, requested_by: str = "local") -> dict:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    job_id = f"{stamp}_{kind}_{opts.get('mode', 'dry-run')}"
    log_path = JOBS_DIR / f"{job_id}.log"
    rc_path = JOBS_DIR / f"{job_id}.rc"
    cmd = build_command(kind, opts)

    runner = [
        sys.executable,
        str(ROOT / "_job_runner.py"),
        "--log",
        str(log_path),
        "--rc",
        str(rc_path),
        "--",
        *cmd,
    ]
    kwargs: dict = {"cwd": str(ROOT)}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        kwargs["close_fds"] = False
    else:
        kwargs["start_new_session"] = True

    # lab_v2 needs the repo root on PYTHONPATH / as cwd for `python -m lab`.
    if kind == "lab_v2":
        kwargs["cwd"] = str(ROOT.parent)

    proc = subprocess.Popen(runner, **kwargs)

    job = {
        "id": job_id,
        "kind": kind,
        "state": "running",
        "pid": proc.pid,
        "cmd": cmd,
        "opts": opts,
        "notes": opts.get("notes") or "",
        "requested_by": requested_by,
        "log_path": str(log_path),
        "rc_path": str(rc_path),
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "ended_utc": None,
        "friendly_summary": opts.get("friendly_summary") or "",
        "experiment_path": opts.get("experiment_path") or "",
    }
    write_job(job)
    return job


def api_key_present() -> bool:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env", override=True)
    key = os.getenv("OPENAI_API_KEY", "")
    return bool(key) and key != "replace_with_your_api_key" and not key.startswith("sk-OmNlM")
