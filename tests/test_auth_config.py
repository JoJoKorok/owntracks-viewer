"""Characterization tests for authentication and runtime configuration."""

from __future__ import annotations

import base64
import json
import os
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from unittest.mock import patch

from owntracks_viewer import auth, config
from tests.support import TemporaryDirectoryTestCase, isolated_environment


def basic_header(username: str, password: str) -> str:
    credentials = base64.b64encode(
        f"{username}:{password}".encode("utf-8")
    ).decode("ascii")
    return f"Basic {credentials}"


class PasswordAuthenticationTests(TemporaryDirectoryTestCase):
    def test_hash_password_round_trips_through_basic_auth(self) -> None:
        user = auth.hash_password("correct horse", iterations=1_000)
        stored = {"realm": "Test", "users": {"alice": user}}

        with patch.object(auth, "load_auth", return_value=stored):
            self.assertTrue(
                auth.verify_basic_auth(basic_header("alice", "correct horse"))
            )
            self.assertFalse(
                auth.verify_basic_auth(basic_header("alice", "wrong password"))
            )

        self.assertEqual(user["iterations"], 1_000)
        self.assertEqual(len(user["salt"]), 32)
        self.assertEqual(len(user["password_hash"]), 64)

    def test_plain_environment_style_credentials_use_constant_compare_path(self) -> None:
        stored = {
            "realm": "Test",
            "plain_users": {"alice": "secret:with:colons"},
            "users": {},
        }

        with patch.object(auth, "load_auth", return_value=stored):
            self.assertTrue(
                auth.verify_basic_auth(
                    basic_header("alice", "secret:with:colons")
                )
            )
            self.assertFalse(auth.verify_basic_auth(basic_header("bob", "secret")))

    def test_missing_or_malformed_headers_are_rejected(self) -> None:
        stored = {"realm": "Test", "users": {}}
        malformed = (
            None,
            "",
            "Bearer token",
            "Basic not-base64",
            "Basic " + base64.b64encode(b"missing-separator").decode("ascii"),
        )

        with patch.object(auth, "load_auth", return_value=stored):
            for header in malformed:
                with self.subTest(header=header):
                    self.assertFalse(auth.verify_basic_auth(header))

    def test_normalizes_legacy_single_user_document(self) -> None:
        normalized = auth.normalize_auth(
            {
                "realm": "Legacy",
                "username": "alice",
                "salt": "00" * 16,
                "password_hash": "11" * 32,
            }
        )

        self.assertEqual(normalized["realm"], "Legacy")
        self.assertEqual(
            normalized["users"]["alice"]["iterations"],
            200_000,
        )

    def test_save_and_load_auth_file_uses_normalized_schema(self) -> None:
        path = self.temp_path / "secrets" / "auth.json"
        legacy = {
            "username": "alice",
            "salt": "00" * 16,
            "password_hash": "11" * 32,
        }

        auth.save_auth(legacy, path)
        loaded = auth.load_auth(path)

        self.assertIn("alice", loaded["users"])
        self.assertNotIn("username", loaded)
        self.assertTrue(path.is_file())


class EnvironmentAuthenticationTests(TemporaryDirectoryTestCase):
    def test_plain_username_and_password_are_loaded_from_environment(self) -> None:
        with isolated_environment(
            OT_VIEWER_USERNAME="alice",
            OT_VIEWER_PASSWORD="secret",
            OT_VIEWER_REALM="Private map",
        ):
            loaded = auth._auth_from_env()

        self.assertEqual(loaded["realm"], "Private map")
        self.assertEqual(loaded["plain_users"], {"alice": "secret"})

    def test_json_auth_takes_precedence_over_individual_variables(self) -> None:
        document = {
            "realm": "JSON realm",
            "users": {
                "alice": {
                    "salt": "00" * 16,
                    "password_hash": "11" * 32,
                    "iterations": 1_000,
                }
            },
        }
        with isolated_environment(
            OT_VIEWER_AUTH_JSON=json.dumps(document),
            OT_VIEWER_USERNAME="ignored",
            OT_VIEWER_PASSWORD="ignored",
        ):
            loaded = auth._auth_from_env()

        self.assertEqual(loaded, document)


class EnvironmentParserTests(TemporaryDirectoryTestCase):
    def test_environment_helpers_apply_defaults_and_conversions(self) -> None:
        with isolated_environment(
            OT_NUMBER="42",
            OT_RATIO="2.5",
            OT_ENABLED="YeS",
            OT_PATH=str(self.temp_path),
            OT_BLANK="",
        ):
            self.assertEqual(config.env("OT_MISSING", "fallback"), "fallback")
            self.assertEqual(config.env("OT_BLANK", "fallback"), "fallback")
            self.assertEqual(config.env_int("OT_NUMBER", 0), 42)
            self.assertEqual(config.env_float("OT_RATIO", 0.0), 2.5)
            self.assertTrue(config.env_bool("OT_ENABLED"))
            self.assertEqual(config.env_path("OT_PATH", "ignored"), self.temp_path)

    def test_load_mqtt_config_prefers_environment_over_json_file(self) -> None:
        config_path = self.temp_path / "mqtt.json"
        config_path.write_text(
            json.dumps(
                {
                    "host": "file-host",
                    "port": 1883,
                    "username": "file-user",
                    "password": "file-password",
                }
            ),
            encoding="utf-8",
        )
        with isolated_environment(
            OT_MQTT_CONFIG_FILE=str(config_path),
            OT_MQTT_HOST="env-host",
            OT_MQTT_USERNAME="env-user",
            OT_MQTT_PASSWORD="env-password",
        ):
            loaded = config.load_mqtt_config()

        self.assertEqual(loaded.host, "env-host")
        self.assertEqual(loaded.port, 1883)
        self.assertEqual(loaded.username, "env-user")
        self.assertEqual(loaded.password, "env-password")
        self.assertEqual(loaded.client_id, "owntracks-logger")
        self.assertEqual(loaded.topic, "owntracks/#")

    def test_load_mqtt_config_lists_missing_values(self) -> None:
        with isolated_environment():
            with self.assertRaisesRegex(
                RuntimeError,
                "OT_MQTT_HOST, OT_MQTT_USERNAME, OT_MQTT_PASSWORD",
            ):
                config.load_mqtt_config()

    def test_runtime_settings_capture_nested_environment_values(self) -> None:
        base_dir = self.temp_path / "application"
        with isolated_environment(
            OT_BASE_DIR=str(base_dir),
            OT_LOG_DIR=str(self.temp_path / "logs"),
            OT_VIEWER_HOST="127.0.0.1",
            OT_VIEWER_PORT="9000",
            OT_VIEWER_TLS="true",
            OT_HISTORY_MAX_DAYS="8",
            OT_HISTORY_MIN_KEEP_DISTANCE_M="12.5",
            OT_COMPRESS_AFTER_DAYS="3",
        ):
            settings = config.load_runtime_settings()

        self.assertEqual(settings.paths.base_dir, base_dir)
        self.assertEqual(settings.paths.auth_file, base_dir / "auth.json")
        self.assertEqual(
            settings.paths.history_results_dir,
            base_dir / "history_results",
        )
        self.assertEqual(settings.viewer.host, "127.0.0.1")
        self.assertEqual(settings.viewer.port, 9000)
        self.assertTrue(settings.viewer.tls)
        self.assertEqual(settings.history.max_days, 8)
        self.assertEqual(settings.history.min_keep_distance_m, 12.5)
        self.assertEqual(settings.retention.compress_after_days, 3)

    def test_runtime_settings_are_immutable_and_slotted(self) -> None:
        with isolated_environment():
            settings = config.load_runtime_settings()

        with self.assertRaises(FrozenInstanceError):
            settings.viewer.port = 9999
        self.assertFalse(hasattr(settings, "__dict__"))
        self.assertFalse(hasattr(settings.viewer, "__dict__"))


class WritableDirectoryTests(TemporaryDirectoryTestCase):
    def test_uses_requested_directory_when_writable(self) -> None:
        requested = self.temp_path / "requested"

        selected = config.writable_dir(requested, "fallback")

        self.assertEqual(selected, requested)
        self.assertTrue(requested.is_dir())
        self.assertEqual(list(requested.glob(".write-test-*")), [])

    def test_uses_fallback_when_requested_path_cannot_be_created(self) -> None:
        blocker = self.temp_path / "not-a-directory"
        blocker.write_text("file", encoding="utf-8")
        fallback_root = self.temp_path / "fallback-root"

        with patch.object(config, "FALLBACK_DATA_DIR", fallback_root):
            selected = config.writable_dir(blocker / "child", "logs")

        self.assertEqual(selected, fallback_root / "logs")
        self.assertTrue(selected.is_dir())

    def test_explicit_settings_return_resolved_copy_without_mutating_globals(
        self,
    ) -> None:
        settings = config.legacy_runtime_settings()
        requested_logs = self.temp_path / "logs"
        requested_results = self.temp_path / "results"
        settings = replace(
            settings,
            paths=replace(
                settings.paths,
                log_dir=requested_logs,
                history_results_dir=requested_results,
                fallback_data_dir=self.temp_path / "fallback",
            ),
        )
        original_log_dir = config.LOG_DIR

        resolved = config.ensure_runtime_dirs(settings)

        self.assertIsNot(resolved, settings)
        self.assertEqual(resolved.paths.log_dir, requested_logs)
        self.assertEqual(resolved.paths.history_results_dir, requested_results)
        self.assertEqual(config.LOG_DIR, original_log_dir)
