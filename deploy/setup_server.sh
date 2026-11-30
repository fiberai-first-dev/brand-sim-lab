#!/usr/bin/env bash
# One-time setup of the Ops Idea Lab on a Linux server (Ubuntu/Debian) on your tailnet.
# Run from inside the cloned repo:   bash deploy/setup_server.sh
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LAB_DIR="$REPO_DIR/lab"
RUN_USER="$(id -un)"
PORT=8501

echo "== Ops Idea Lab setup in $REPO_DIR (user: $RUN_USER)"

# 1. Python 3.10+ with venv
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
  echo "Python 3.10 or newer is required."; exit 1
fi
if ! python3 -m venv --help >/dev/null 2>&1; then
  sudo apt-get update && sudo apt-get install -y python3-venv
fi

# 2. Virtual environment + requirements
[ -d "$REPO_DIR/.venv" ] || python3 -m venv "$REPO_DIR/.venv"
"$REPO_DIR/.venv/bin/pip" install --upgrade pip -q
"$REPO_DIR/.venv/bin/pip" install -r "$LAB_DIR/requirements.txt" -q

# 3. Secrets (never in git)
if [ ! -f "$LAB_DIR/.env" ]; then
  read -r -s -p "OpenAI API key: " KEY; echo
  read -r -p "PIN for the Admin page (leave empty for none): " PIN
  umask 077
  { echo "OPENAI_API_KEY=$KEY"; echo "BRAND_MODEL=gpt-4o-mini"; echo "FYBUD_MODEL=gpt-5-mini";
    [ -n "$PIN" ] && echo "LAB_HOST_PIN=$PIN"; } > "$LAB_DIR/.env"
  echo "Wrote $LAB_DIR/.env (readable only by $RUN_USER)"
fi

# 4. systemd service (listens on 127.0.0.1 only; Tailscale Serve exposes it to the tailnet)
sudo tee /etc/systemd/system/idealab.service >/dev/null <<UNIT
[Unit]
Description=FyBud Ops Idea Lab
After=network-online.target

[Service]
User=$RUN_USER
WorkingDirectory=$LAB_DIR
EnvironmentFile=$LAB_DIR/.env
ExecStart=$REPO_DIR/.venv/bin/streamlit run webapp/Home.py --server.address 127.0.0.1 --server.port $PORT --server.headless true --browser.gatherUsageStats false
Restart=on-failure
KillMode=process

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now idealab
sudo systemctl restart idealab

echo -n "== Waiting for the lab to start"
for i in $(seq 1 30); do
  if curl -fs "http://127.0.0.1:$PORT/_stcore/health" >/dev/null 2>&1; then echo " ok"; break; fi
  echo -n "."; sleep 2
  if [ "$i" = 30 ]; then echo; echo "Lab did not start. Check: journalctl -u idealab -n 50"; exit 1; fi
done

# 5. Share on the tailnet only
if command -v tailscale >/dev/null 2>&1; then
  sudo tailscale serve --bg "$PORT"
  echo; sudo tailscale serve status
  echo "== Done. Open the https://...ts.net address above from any device on your tailnet."
else
  echo "Tailscale is not installed. Install it: curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up"
  echo "Then run: sudo tailscale serve --bg $PORT"
fi
