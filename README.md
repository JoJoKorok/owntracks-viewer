# OwnTracks Viewer

A small OwnTracks location logger and web viewer designed for an Oracle Cloud micro server. It uses only the Python standard library: no `pip install`, no npm, no external Python packages, and no CDN JavaScript in the app.

## What Is Included

- `owntracks_viewer.mqtt_logger`: MQTT-over-TLS logger for OwnTracks topics.
- `owntracks_viewer.server`: password-protected web viewer for latest location and history searches.
- `owntracks_viewer.history_search`: bounded history search with route sampling and stop detection.
- `owntracks_viewer.cleanup_logs`: daily compression/retention helper.
- `deploy/systemd`: Oracle Linux service templates.
- `render.yaml`: optional Render Blueprint using dashboard-managed secrets.

## Repo Layout

```text
owntracks_viewer/        Python stdlib application code
deploy/systemd/          systemd units and env examples
deploy/oracle/           Oracle copy/install helper
config/                  non-secret config examples
render.yaml              optional Render deployment blueprint
SECURITY.md              what must stay out of Git
```

## Sensitive Data

The old server export included credentials and location history. Rotate those credentials before publishing this repo. The cleaned repo intentionally excludes:

- `auth.json`, `config.json`, `.env`, `*.pem`, `*.key`
- `logs/`, `history_results/`, `*.jsonl`, `*.jsonl.gz`
- backups, old code dumps, shell history, SSH files, and compiled artifacts

## Oracle Deployment

Copy the repo to the server, then create secret env files from the examples:

```sh
sudo mkdir -p /etc/owntracks-viewer
sudo cp deploy/systemd/viewer.env.example /etc/owntracks-viewer/viewer.env
sudo cp deploy/systemd/logger.env.example /etc/owntracks-viewer/logger.env
sudo chmod 600 /etc/owntracks-viewer/*.env
```

Edit both env files with your real values. Then create the viewer auth file:

```sh
OT_VIEWER_AUTH_FILE=/etc/owntracks-viewer/auth.json python3 -m owntracks_viewer.auth
sudo chmod 600 /etc/owntracks-viewer/auth.json
```

If you want the built-in HTTPS server, place `cert.pem` and `key.pem` at the paths in `viewer.env`. For a quick self-signed cert:

```sh
sudo openssl req -x509 -newkey rsa:2048 -nodes \
  -keyout /etc/owntracks-viewer/key.pem \
  -out /etc/owntracks-viewer/cert.pem \
  -days 365 \
  -subj "/CN=owntracks-viewer"
sudo chmod 600 /etc/owntracks-viewer/key.pem /etc/owntracks-viewer/cert.pem
```

Install and start services:

```sh
sh deploy/oracle/install.sh
sudo systemctl start owntracks-logger owntracks-viewer owntracks-cleanup.timer
sudo systemctl status owntracks-logger owntracks-viewer
```

The viewer defaults to `https://SERVER_IP:8787/` when `OT_VIEWER_TLS=true`.

## Render Deployment

Render is not a standalone secret manager for a process running on Oracle. Render environment variables and secret files are available to services running on Render. This repo is wired so the same env variable names work in Render and in Oracle systemd env files.

The included `render.yaml` runs the MQTT logger and web viewer in one Render web service so they can share one persistent disk at `/data`. When creating the Blueprint, Render prompts for every `sync: false` value:

- `OT_VIEWER_USERNAME`
- `OT_VIEWER_PASSWORD`
- `OT_MQTT_HOST`
- `OT_MQTT_USERNAME`
- `OT_MQTT_PASSWORD`

Render terminates HTTPS at the platform edge, so the Blueprint sets `OT_VIEWER_TLS=false`.

## Useful Commands

Run the viewer locally without TLS:

```sh
OT_VIEWER_USERNAME=admin OT_VIEWER_PASSWORD=change-me OT_VIEWER_TLS=false python3 -m owntracks_viewer.server
```

Run the logger locally:

```sh
OT_MQTT_HOST=broker.example.com \
OT_MQTT_USERNAME=owntracks-user \
OT_MQTT_PASSWORD=secret \
python3 -m owntracks_viewer.mqtt_logger
```

Run a history search:

```sh
python3 -m owntracks_viewer.history_search \
  --device user/device \
  --start 2026-06-01T00:00:00+00:00 \
  --end 2026-06-02T00:00:00+00:00
```
