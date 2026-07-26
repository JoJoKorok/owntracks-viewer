# Performance Baseline

Measure before and after resource-oriented changes:

```sh
python3 tools/measure_baseline.py
```

The script records Python and operating-system details, interpreter RSS before
and after importing the application, import time, and characterization-suite
runtime. It does not open a network listener or contact an MQTT broker.

Run the same command on the Oracle micro instance and retain its JSON output
with the deployment notes. Measurements from a development workstation are
useful for regression comparisons but are not substitutes for the target
instance.

For the running Oracle service, also record:

```sh
systemctl show owntracks-viewer --property=MemoryCurrent,MemoryPeak
systemctl show owntracks-logger --property=MemoryCurrent,MemoryPeak
/usr/bin/time -v python3 -m owntracks_viewer.history_search \
  --device user/device \
  --start 2026-07-01T00:00:00+00:00 \
  --end 2026-07-02T00:00:00+00:00
```

Use an anonymized device and representative date range. Record idle memory,
peak memory, elapsed search time, daily log size, Python version, and VM shape.
