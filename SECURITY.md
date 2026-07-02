# Security Notes

Do not commit live OwnTracks logs, broker credentials, `auth.json`, private keys, TLS certificates, shell history, or server-home exports.

The original server export contained runtime secrets and location history. Before publishing this repository, rotate any broker password, viewer password, token, certificate, or key that existed in that export.

Use one of these patterns instead:

- Oracle/systemd: store secrets in `/etc/owntracks-viewer/viewer.env`, `/etc/owntracks-viewer/logger.env`, and `/etc/owntracks-viewer/auth.json` with mode `600`.
- Render: use Dashboard environment variables or secret files. In `render.yaml`, `sync: false` marks values that Render prompts for instead of storing in Git.

Location logs are personal data. Keep `logs/` and `history_results/` off GitHub unless you have intentionally anonymized them.
