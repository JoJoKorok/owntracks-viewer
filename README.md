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

Every deployer must provide their own MQTT broker settings. The project intentionally does not include a broker hostname, username, or password in source control. Use `.env.example` as the list of required values.

The included `render.yaml` runs the MQTT logger and web viewer in one Render web service so they can share one persistent disk at `/data`. When creating the Blueprint, Render prompts for every `sync: false` value:

- `OT_VIEWER_USERNAME`
- `OT_VIEWER_PASSWORD`
- `OT_MQTT_HOST`
- `OT_MQTT_USERNAME`
- `OT_MQTT_PASSWORD`

Render terminates HTTPS at the platform edge, so the Blueprint sets `OT_VIEWER_TLS=false`.

If you create a Render web service manually instead of using the Blueprint, use:

```text
Build Command: python -m compileall owntracks_viewer
Start Command: python -m owntracks_viewer.combined
Health Check Path: /healthz
```

Set these environment variables:

```text
OT_VIEWER_USERNAME=your-viewer-username
OT_VIEWER_PASSWORD=your-viewer-password
OT_MQTT_HOST=your-broker-hostname
OT_MQTT_PORT=8883
OT_MQTT_USERNAME=your-broker-username
OT_MQTT_PASSWORD=your-broker-password
OT_MQTT_CLIENT_ID=render-owntracks-logger
OT_MQTT_TOPIC=owntracks/#
OT_VIEWER_TLS=false
OT_LOG_DIR=/data/logs
OT_HISTORY_RESULTS_DIR=/data/history_results
```

Add a persistent disk if you want logs/history to survive restarts:

```text
Disk name: owntracks-data
Mount path: /data
Size: 1 GB
```

Without a disk mounted at `/data`, the app falls back to `/tmp/owntracks-viewer` so the health check and viewer still start, but stored logs are temporary.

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

## Tests

The characterization suite uses only the Python standard library:

```sh
python3 -m compileall -q owntracks_viewer tests
python3 -m unittest discover -s tests -v
```

Run both commands from the repository root before committing. They are also
the checks run by the lightweight GitHub Actions workflow.

For a local resource baseline, run:

```sh
python3 tools/measure_baseline.py
```

This reports import time and memory change, then runs the same characterization
suite and records its runtime. Use `--skip-tests` when only the import
measurement is needed. See `docs/performance-baseline.md` for the equivalent
Oracle service measurements and comparison guidance.

See `docs/integration-verification.md` for the local end-to-end smoke coverage
and the deployment checks that still require the target host and MQTT broker.
