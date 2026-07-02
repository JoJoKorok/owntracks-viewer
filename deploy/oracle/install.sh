#!/bin/sh
set -eu

APP_DIR=/home/opc/owntracks-viewer
LOG_DIR=/home/opc/owntracks-logger/logs
SECRET_DIR=/etc/owntracks-viewer

sudo mkdir -p "$APP_DIR" "$LOG_DIR" "$SECRET_DIR"
sudo chown -R opc:opc "$APP_DIR" /home/opc/owntracks-logger
sudo chmod 700 "$SECRET_DIR"

cp -R owntracks_viewer config deploy render.yaml README.md SECURITY.md "$APP_DIR"/

sudo cp deploy/systemd/owntracks-*.service /etc/systemd/system/
sudo cp deploy/systemd/owntracks-cleanup.timer /etc/systemd/system/

sudo systemctl daemon-reload
sudo systemctl enable owntracks-logger.service owntracks-viewer.service owntracks-cleanup.timer

echo "Create /etc/owntracks-viewer/viewer.env and logger.env from deploy/systemd/*.example before starting services."
