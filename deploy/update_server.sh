#!/usr/bin/env bash
# Pull the latest code and restart the lab.   bash deploy/update_server.sh
set -euo pipefail
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_DIR"
if grep -ls '"state": *"running"' lab/jobs/*.json >/dev/null 2>&1; then
  echo "A test is still running (see lab/jobs/). Try again when it finishes."; exit 1
fi
git pull --ff-only
"$REPO_DIR/.venv/bin/pip" install -r lab/requirements.txt -q
sudo systemctl restart idealab
echo "Updated and restarted."
