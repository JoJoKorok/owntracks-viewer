"""Shared runtime configuration.

All settings come from environment variables so the same code can run under
systemd on Oracle Linux or in Render with dashboard-managed secrets.
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value


def env_int(name: str, default: int) -> int:
    value = env(name)
    if value is None:
        return default
    return int(value)


def env_float(name: str, default: float) -> float:
    value = env(name)
    if value is None:
        return default
    return float(value)


def env_bool(name: str, default: bool = False) -> bool:
    value = env(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_path(name: str, default: str) -> Path:
    return Path(env(name, default)).expanduser()


BASE_DIR = env_path("OT_BASE_DIR", "/home/opc/owntracks-viewer")
LOG_DIR = env_path("OT_LOG_DIR", "/home/opc/owntracks-logger/logs")
AUTH_FILE = env_path("OT_VIEWER_AUTH_FILE", str(BASE_DIR / "auth.json"))
HISTORY_RESULTS_DIR = env_path(
    "OT_HISTORY_RESULTS_DIR",
    str(BASE_DIR / "history_results"),
)
FALLBACK_DATA_DIR = env_path(
    "OT_FALLBACK_DATA_DIR",
    str(Path(tempfile.gettempdir()) / "owntracks-viewer"),
)

VIEWER_HOST = env("OT_VIEWER_HOST", "0.0.0.0") or "0.0.0.0"
VIEWER_PORT = env_int("PORT", env_int("OT_VIEWER_PORT", 8787))
VIEWER_TLS = env_bool("OT_VIEWER_TLS", False)
VIEWER_CERT_FILE = env_path("OT_VIEWER_CERT_FILE", str(BASE_DIR / "cert.pem"))
VIEWER_KEY_FILE = env_path("OT_VIEWER_KEY_FILE", str(BASE_DIR / "key.pem"))

LATEST_SCAN_FILES = env_int("OT_LATEST_SCAN_FILES", 3)
LATEST_MAX_LINES_PER_FILE = env_int("OT_LATEST_MAX_LINES_PER_FILE", 1000)

HISTORY_MAX_DAYS = env_int("OT_HISTORY_MAX_DAYS", 4)
HISTORY_TIMEOUT_SECONDS = env_int("OT_HISTORY_TIMEOUT_SECONDS", 25)
HISTORY_MAX_MATCH_POINTS = env_int("OT_HISTORY_MAX_MATCH_POINTS", 20000)
HISTORY_MAX_DISPLAY_POINTS = env_int("OT_HISTORY_MAX_DISPLAY_POINTS", 800)
HISTORY_MAX_PREFILTER_POINTS = env_int("OT_HISTORY_MAX_PREFILTER_POINTS", 3000)
HISTORY_MIN_KEEP_DISTANCE_M = env_float("OT_HISTORY_MIN_KEEP_DISTANCE_M", 25.0)
HISTORY_MIN_KEEP_SECONDS = env_int("OT_HISTORY_MIN_KEEP_SECONDS", 30)
STOP_RADIUS_M = env_float("OT_STOP_RADIUS_M", 200.0)
STOP_MIN_SECONDS = env_int("OT_STOP_MIN_SECONDS", 900)
MAX_STOPS = env_int("OT_MAX_STOPS", 300)

COMPRESS_AFTER_DAYS = env_int("OT_COMPRESS_AFTER_DAYS", 7)
DELETE_AFTER_DAYS = env_int("OT_DELETE_AFTER_DAYS", 180)


@dataclass(frozen=True)
class MqttConfig:
    host: str
    port: int
    username: str
    password: str
    client_id: str
    topic: str


def _load_json_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def load_mqtt_config() -> MqttConfig:
    config_file = env("OT_MQTT_CONFIG_FILE")
    data: dict[str, Any] = {}
    if config_file:
        data.update(_load_json_config(Path(config_file).expanduser()))

    values = {
        "host": env("OT_MQTT_HOST", data.get("host")),
        "port": env("OT_MQTT_PORT", str(data.get("port", 8883))),
        "username": env("OT_MQTT_USERNAME", data.get("username")),
        "password": env("OT_MQTT_PASSWORD", data.get("password")),
        "client_id": env("OT_MQTT_CLIENT_ID", data.get("client_id", "owntracks-logger")),
        "topic": env("OT_MQTT_TOPIC", data.get("topic", "owntracks/#")),
    }

    missing = [key for key, value in values.items() if value in (None, "")]
    if missing:
        names = ", ".join(f"OT_MQTT_{name.upper()}" for name in missing)
        raise RuntimeError(f"Missing MQTT configuration: {names}")

    return MqttConfig(
        host=str(values["host"]),
        port=int(str(values["port"])),
        username=str(values["username"]),
        password=str(values["password"]),
        client_id=str(values["client_id"]),
        topic=str(values["topic"]),
    )


def _is_writable_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".write-test-{os.getpid()}-{uuid.uuid4().hex}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def writable_dir(path: Path, fallback_name: str) -> Path:
    if _is_writable_dir(path):
        return path

    fallback = FALLBACK_DATA_DIR / fallback_name
    if _is_writable_dir(fallback):
        print(
            f"Warning: {path} is not writable; using {fallback} instead.",
            flush=True,
        )
        return fallback

    raise RuntimeError(f"Neither {path} nor {fallback} is writable.")


def ensure_runtime_dirs() -> None:
    global LOG_DIR, HISTORY_RESULTS_DIR

    LOG_DIR = writable_dir(LOG_DIR, "logs")
    HISTORY_RESULTS_DIR = writable_dir(HISTORY_RESULTS_DIR, "history_results")


