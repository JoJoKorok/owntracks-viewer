"""Shared runtime configuration.

All settings come from environment variables so the same code can run under
systemd on Oracle Linux or in Render with dashboard-managed secrets.
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from dataclasses import dataclass, replace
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


@dataclass(frozen=True, slots=True)
class MqttConfig:
    host: str
    port: int
    username: str
    password: str
    client_id: str
    topic: str


@dataclass(frozen=True, slots=True)
class RuntimePaths:
    """Configured filesystem locations before writable fallback resolution."""

    base_dir: Path
    log_dir: Path
    auth_file: Path
    history_results_dir: Path
    fallback_data_dir: Path


@dataclass(frozen=True, slots=True)
class ViewerSettings:
    """HTTP listener and TLS settings."""

    host: str
    port: int
    tls: bool
    cert_file: Path
    key_file: Path


@dataclass(frozen=True, slots=True)
class HistorySettings:
    """Bounds used by latest-state and history queries."""

    latest_scan_files: int
    latest_max_lines_per_file: int
    max_days: int
    timeout_seconds: int
    max_match_points: int
    max_display_points: int
    max_prefilter_points: int
    min_keep_distance_m: float
    min_keep_seconds: int
    stop_radius_m: float
    stop_min_seconds: int
    max_stops: int


@dataclass(frozen=True, slots=True)
class RetentionSettings:
    """Log compression and expiration thresholds."""

    compress_after_days: int
    delete_after_days: int


@dataclass(frozen=True, slots=True)
class RuntimeSettings:
    """Immutable snapshot of non-MQTT process configuration."""

    paths: RuntimePaths
    viewer: ViewerSettings
    history: HistorySettings
    retention: RetentionSettings

    @classmethod
    def from_environment(cls) -> "RuntimeSettings":
        base_dir = env_path("OT_BASE_DIR", "/home/opc/owntracks-viewer")
        log_dir = env_path("OT_LOG_DIR", "/home/opc/owntracks-logger/logs")
        history_results_dir = env_path(
            "OT_HISTORY_RESULTS_DIR",
            str(base_dir / "history_results"),
        )

        return cls(
            paths=RuntimePaths(
                base_dir=base_dir,
                log_dir=log_dir,
                auth_file=env_path(
                    "OT_VIEWER_AUTH_FILE",
                    str(base_dir / "auth.json"),
                ),
                history_results_dir=history_results_dir,
                fallback_data_dir=env_path(
                    "OT_FALLBACK_DATA_DIR",
                    str(Path(tempfile.gettempdir()) / "owntracks-viewer"),
                ),
            ),
            viewer=ViewerSettings(
                host=env("OT_VIEWER_HOST", "0.0.0.0") or "0.0.0.0",
                port=env_int("PORT", env_int("OT_VIEWER_PORT", 8787)),
                tls=env_bool("OT_VIEWER_TLS", False),
                cert_file=env_path(
                    "OT_VIEWER_CERT_FILE",
                    str(base_dir / "cert.pem"),
                ),
                key_file=env_path(
                    "OT_VIEWER_KEY_FILE",
                    str(base_dir / "key.pem"),
                ),
            ),
            history=HistorySettings(
                latest_scan_files=env_int("OT_LATEST_SCAN_FILES", 3),
                latest_max_lines_per_file=env_int(
                    "OT_LATEST_MAX_LINES_PER_FILE",
                    1000,
                ),
                max_days=env_int("OT_HISTORY_MAX_DAYS", 4),
                timeout_seconds=env_int("OT_HISTORY_TIMEOUT_SECONDS", 25),
                max_match_points=env_int(
                    "OT_HISTORY_MAX_MATCH_POINTS",
                    20000,
                ),
                max_display_points=env_int(
                    "OT_HISTORY_MAX_DISPLAY_POINTS",
                    800,
                ),
                max_prefilter_points=env_int(
                    "OT_HISTORY_MAX_PREFILTER_POINTS",
                    3000,
                ),
                min_keep_distance_m=env_float(
                    "OT_HISTORY_MIN_KEEP_DISTANCE_M",
                    25.0,
                ),
                min_keep_seconds=env_int(
                    "OT_HISTORY_MIN_KEEP_SECONDS",
                    30,
                ),
                stop_radius_m=env_float("OT_STOP_RADIUS_M", 200.0),
                stop_min_seconds=env_int("OT_STOP_MIN_SECONDS", 900),
                max_stops=env_int("OT_MAX_STOPS", 300),
            ),
            retention=RetentionSettings(
                compress_after_days=env_int("OT_COMPRESS_AFTER_DAYS", 7),
                delete_after_days=env_int("OT_DELETE_AFTER_DAYS", 180),
            ),
        )


def load_runtime_settings() -> RuntimeSettings:
    """Read a new immutable configuration snapshot from the environment."""
    return RuntimeSettings.from_environment()


def legacy_runtime_settings() -> RuntimeSettings:
    """Snapshot the compatibility globals, including any caller overrides."""
    return RuntimeSettings(
        paths=RuntimePaths(
            base_dir=BASE_DIR,
            log_dir=LOG_DIR,
            auth_file=AUTH_FILE,
            history_results_dir=HISTORY_RESULTS_DIR,
            fallback_data_dir=FALLBACK_DATA_DIR,
        ),
        viewer=ViewerSettings(
            host=VIEWER_HOST,
            port=VIEWER_PORT,
            tls=VIEWER_TLS,
            cert_file=VIEWER_CERT_FILE,
            key_file=VIEWER_KEY_FILE,
        ),
        history=HistorySettings(
            latest_scan_files=LATEST_SCAN_FILES,
            latest_max_lines_per_file=LATEST_MAX_LINES_PER_FILE,
            max_days=HISTORY_MAX_DAYS,
            timeout_seconds=HISTORY_TIMEOUT_SECONDS,
            max_match_points=HISTORY_MAX_MATCH_POINTS,
            max_display_points=HISTORY_MAX_DISPLAY_POINTS,
            max_prefilter_points=HISTORY_MAX_PREFILTER_POINTS,
            min_keep_distance_m=HISTORY_MIN_KEEP_DISTANCE_M,
            min_keep_seconds=HISTORY_MIN_KEEP_SECONDS,
            stop_radius_m=STOP_RADIUS_M,
            stop_min_seconds=STOP_MIN_SECONDS,
            max_stops=MAX_STOPS,
        ),
        retention=RetentionSettings(
            compress_after_days=COMPRESS_AFTER_DAYS,
            delete_after_days=DELETE_AFTER_DAYS,
        ),
    )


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


def writable_dir(
    path: Path,
    fallback_name: str,
    fallback_data_dir: Path | None = None,
) -> Path:
    if _is_writable_dir(path):
        return path

    fallback = (fallback_data_dir or FALLBACK_DATA_DIR) / fallback_name
    if _is_writable_dir(fallback):
        print(
            f"Warning: {path} is not writable; using {fallback} instead.",
            flush=True,
        )
        return fallback

    raise RuntimeError(f"Neither {path} nor {fallback} is writable.")


def ensure_runtime_dirs(
    settings: RuntimeSettings | None = None,
) -> RuntimeSettings | None:
    """Resolve writable directories.

    Legacy callers retain the historical module-global updates. New entry
    points can pass an immutable settings snapshot and receive a resolved copy.
    """
    global LOG_DIR, HISTORY_RESULTS_DIR

    if settings is not None:
        paths = settings.paths
        resolved_paths = replace(
            paths,
            log_dir=writable_dir(
                paths.log_dir,
                "logs",
                paths.fallback_data_dir,
            ),
            history_results_dir=writable_dir(
                paths.history_results_dir,
                "history_results",
                paths.fallback_data_dir,
            ),
        )
        return replace(settings, paths=resolved_paths)

    LOG_DIR = writable_dir(LOG_DIR, "logs")
    HISTORY_RESULTS_DIR = writable_dir(HISTORY_RESULTS_DIR, "history_results")
    return None


