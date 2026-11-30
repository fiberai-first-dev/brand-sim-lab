# Deploying the Ops Idea Lab on a server in your tailnet

Needs: a Linux server (Ubuntu/Debian) with Python 3.10+, git, and Tailscale.

First time, on the server:

    git clone <your private repo URL> ~/fill-rate-poc
    cd ~/fill-rate-poc
    bash deploy/setup_server.sh

It installs the requirements, asks for the OpenAI key and an Admin PIN (stored in
lab/.env, never in git), runs the lab as the `idealab` systemd service on
127.0.0.1:8501, and shares it on your tailnet with `tailscale serve`.

Updating later, on the server:

    bash deploy/update_server.sh

Useful:

    sudo systemctl status idealab        # is it running?
    journalctl -u idealab -n 50          # recent logs
    sudo tailscale serve status          # the tailnet URL

Data is plain files (no database): lab/library, lab/experiments, lab/review, lab/jobs.
Back up those folders if the tests matter.
