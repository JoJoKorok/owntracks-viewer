# Integration Verification

The standard-library test suite includes a practical local integration smoke
that exercises the application without external services or real location
history:

- writes an OwnTracks location through the MQTT JSONL persistence boundary;
- validates the exact JSONL record shape and reloads the latest device state;
- runs and persists a bounded history query;
- starts the HTTP handler on an ephemeral loopback port;
- verifies the unauthenticated health endpoint, authentication rejection, and
  authenticated latest page.

Run the complete local verification from the repository root:

```sh
python3 -m compileall -q owntracks_viewer tests
python3 -m unittest discover -s tests -v
python3 tools/measure_baseline.py
```

The smoke uses temporary directories and a loopback-only ephemeral HTTP port.
It does not connect to an MQTT broker, modify production data, or test TLS
certificate deployment. Before deploying, separately verify the configured
broker subscription, TLS certificate chain, systemd services, persistent
storage mount, and representative history performance on the target host.
