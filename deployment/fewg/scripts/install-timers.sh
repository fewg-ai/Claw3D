#!/usr/bin/env bash
# Installs systemd timers for monitoring (5 min) and backups (daily).
# Run once by the deploy job; safe to re-run.
set -euo pipefail

DEPLOY_DIR="${DEPLOY_DIR:-/opt/fewg/claw3d}"
RUN_USER="$(id -un)"

sudo tee /etc/systemd/system/fewg-claw3d-monitor.service >/dev/null <<EOF
[Unit]
Description=FEWG Claw3D health monitor
After=docker.service

[Service]
Type=oneshot
User=${RUN_USER}
ExecStart=${DEPLOY_DIR}/scripts/monitor.sh
EOF

sudo tee /etc/systemd/system/fewg-claw3d-monitor.timer >/dev/null <<'EOF'
[Unit]
Description=Run FEWG Claw3D health monitor every 5 minutes

[Timer]
OnBootSec=3min
OnUnitActiveSec=5min
Persistent=true

[Install]
WantedBy=timers.target
EOF

sudo tee /etc/systemd/system/fewg-claw3d-backup.service >/dev/null <<EOF
[Unit]
Description=FEWG Claw3D configuration backup
After=docker.service

[Service]
Type=oneshot
User=${RUN_USER}
ExecStart=${DEPLOY_DIR}/scripts/backup.sh daily
EOF

sudo tee /etc/systemd/system/fewg-claw3d-backup.timer >/dev/null <<'EOF'
[Unit]
Description=Daily FEWG Claw3D configuration backup (02:30 Asia/Kolkata)

[Timer]
OnCalendar=*-*-* 02:30:00 Asia/Kolkata
Persistent=true

[Install]
WantedBy=timers.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now fewg-claw3d-monitor.timer fewg-claw3d-backup.timer
echo "timers installed: fewg-claw3d-monitor.timer, fewg-claw3d-backup.timer"
