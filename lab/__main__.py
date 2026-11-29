"""CLI: python -m lab run experiments/<id>/experiment.yaml"""
from __future__ import annotations

import argparse
import json
import sys


def _cmd_run(args: argparse.Namespace) -> int:
    from lab.core.session import SessionError, run_experiment

    try:
        run_dir = run_experiment(args.experiment)
    except SessionError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"Run complete: {run_dir}")
    usage_path = run_dir / "usage.json"
    if usage_path.is_file():
        usage = json.loads(usage_path.read_text(encoding="utf-8"))
        print(
            "Cost: "
            f"usd={usage.get('usd', 0)} "
            f"calls={usage.get('calls', 0)} "
            f"tokens_in={usage.get('tokens_in', 0)} "
            f"tokens_out={usage.get('tokens_out', 0)}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lab", description="FyBud Idea Lab CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Run an experiment.yaml")
    run_p.add_argument(
        "experiment",
        help="Path to experiment.yaml (absolute, cwd-relative, or under lab/)",
    )
    run_p.set_defaults(func=_cmd_run)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
