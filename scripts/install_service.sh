#!/usr/bin/env bash
set -euo pipefail

SERVICE_NAME="mineru-gpu-callback-service"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
START_SCRIPT="$SCRIPT_DIR/docker_start.sh"
STOP_SCRIPT="$SCRIPT_DIR/docker_stop.sh"

if [[ "$EUID" -ne 0 ]]; then
  echo "请使用 sudo 执行: sudo bash $0"
  exit 1
fi

cat > "$SERVICE_FILE" <<EOF
[Unit]
Description=MinerU GPU Callback Docker Service
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/bash $START_SCRIPT
ExecStop=/bin/bash $STOP_SCRIPT
WorkingDirectory=$PROJECT_ROOT
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable "$SERVICE_NAME"
systemctl start "$SERVICE_NAME"

echo "已安装并启动: $SERVICE_NAME"
