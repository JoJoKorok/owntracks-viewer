"""Characterization tests for the web-facing state and log retention."""

from __future__ import annotations

import gzip
import json
import os
from pathlib import Path
from unittest.mock import patch

from owntracks_viewer import cleanup_logs, config, server
from tests.support import TemporaryDirectoryTestCase


class LatestLocationTests(TemporaryDirectoryTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.log_dir = self.temp_path / "logs"
        self.log_dir.mkdir()

    def write_records(self, name: str, records: list[dict]) -> None:
        path = self.log_dir / name
        path.write_text(
            "".join(json.dumps(record) + "\n" for record in records),
            encoding="utf-8",
        )

    def test_recent_files_uses_sorted_names_and_configured_count(self) -> None:
        for name in (
            "2026-07-22.jsonl",
            "2026-07-23.jsonl.gz",
            "2026-07-24.jsonl",
            "2026-07-25.jsonl",
        ):
            (self.log_dir / name).touch()

        with (
            patch.object(config, "LOG_DIR", self.log_dir),
            patch.object(config, "LATEST_SCAN_FILES", 2),
        ):
            selected = server.recent_files()

        self.assertEqual(
            [path.name for path in selected],
            ["2026-07-24.jsonl", "2026-07-25.jsonl"],
        )

    def test_load_latest_tracks_location_and_lwt_sequence(self) -> None:
        records = [
            {
                "topic": "owntracks/alice/phone",
                "payload": json.dumps(
                    {
                        "_type": "location",
                        "tst": 1_700_000_000,
                        "lat": 38.9,
                        "lon": -77.0,
                        "acc": 8,
                        "batt": 80,
                        "conn": "w",
                        "m": 3,
                    }
                ),
            },
            {
                "topic": "owntracks/alice/phone",
                "payload": json.dumps(
                    {"_type": "lwt", "tst": 1_700_000_100}
                ),
            },
            {
                "topic": "owntracks/bob/watch",
                "payload": "not-json",
            },
        ]
        self.write_records("2026-07-25.jsonl", records)

        with (
            patch.object(config, "LOG_DIR", self.log_dir),
            patch.object(config, "LATEST_SCAN_FILES", 3),
            patch.object(config, "LATEST_MAX_LINES_PER_FILE", 1_000),
            patch.object(server.time, "time", return_value=1_700_000_200),
        ):
            devices = server.load_latest()

        alice = devices["alice/phone"]
        self.assertEqual(alice["latest"]["lat"], 38.9)
        self.assertEqual(alice["latest"]["ago"], "3m ago")
        self.assertEqual(alice["latest"]["mode"], "Move mode (m=3)")
        self.assertGreater(
            alice["last_lwt"]["seq"],
            alice["latest"]["seq"],
        )
        self.assertEqual(
            devices["bob/watch"],
            {"latest": None, "last_lwt": None},
        )

    def test_line_limit_keeps_only_tail_of_each_file(self) -> None:
        records = [
            {
                "topic": "owntracks/alice/old",
                "payload": json.dumps(
                    {"_type": "location", "tst": 100, "lat": 1, "lon": 2}
                ),
            },
            {
                "topic": "owntracks/alice/current",
                "payload": json.dumps(
                    {"_type": "location", "tst": 200, "lat": 3, "lon": 4}
                ),
            },
        ]
        self.write_records("2026-07-25.jsonl", records)

        with (
            patch.object(config, "LOG_DIR", self.log_dir),
            patch.object(config, "LATEST_SCAN_FILES", 1),
            patch.object(config, "LATEST_MAX_LINES_PER_FILE", 1),
        ):
            devices = server.load_latest()

        self.assertNotIn("alice/old", devices)
        self.assertIn("alice/current", devices)


class RequestValidationTests(TemporaryDirectoryTestCase):
    def test_build_iso_converts_selected_offset_to_utc(self) -> None:
        params = {
            "tz_offset": ["-240"],
            "start_date": ["2026-07-25"],
            "start_hour": ["19"],
            "start_minute": ["30"],
            "start_second": [""],
        }

        result = server.build_iso_with_tz(params, "start")

        self.assertEqual(result, "2026-07-25T23:30:00+00:00")

    def test_validate_range_rejects_reverse_and_oversized_ranges(self) -> None:
        with self.assertRaisesRegex(ValueError, "before start"):
            server.validate_range(
                "2026-07-26T00:00:00+00:00",
                "2026-07-25T00:00:00+00:00",
            )

        with (
            patch.object(config, "HISTORY_MAX_DAYS", 4),
            self.assertRaisesRegex(ValueError, "limited to 4 days"),
        ):
            server.validate_range(
                "2026-07-20T00:00:00+00:00",
                "2026-07-25T00:00:01+00:00",
            )

    def test_health_endpoint_bypasses_authentication(self) -> None:
        handler = object.__new__(server.Handler)
        handler.path = "/healthz"
        responses: list[tuple[int, bytes, str]] = []
        handler.send_bytes = lambda status, body, content_type: responses.append(
            (status, body, content_type)
        )
        handler.require_auth = lambda: self.fail(
            "health endpoint unexpectedly required authentication"
        )

        handler.do_GET()

        self.assertEqual(
            responses,
            [(200, b"ok\n", "text/plain; charset=utf-8")],
        )


class CleanupTests(TemporaryDirectoryTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.log_dir = self.temp_path / "logs"
        self.log_dir.mkdir()

    def test_compress_file_writes_readable_gzip_and_removes_source(self) -> None:
        source = self.log_dir / "2026-07-20.jsonl"
        source.write_text('{"message":"hello"}\n', encoding="utf-8")

        cleanup_logs.compress_file(source)

        compressed = self.log_dir / "2026-07-20.jsonl.gz"
        self.assertFalse(source.exists())
        self.assertTrue(compressed.is_file())
        with gzip.open(compressed, "rt", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), '{"message":"hello"}\n')

    def test_main_compresses_and_deletes_files_at_age_thresholds(self) -> None:
        now = self.log_dir.stat().st_mtime
        source = self.log_dir / "2026-07-20.jsonl"
        expired = self.log_dir / "2025-01-01.jsonl.gz"
        recent = self.log_dir / "2026-07-25.jsonl"
        source.write_text("source\n", encoding="utf-8")
        with gzip.open(expired, "wt", encoding="utf-8") as handle:
            handle.write("expired\n")
        recent.write_text("recent\n", encoding="utf-8")
        os.utime(source, (now - 8 * 86_400, now - 8 * 86_400))
        os.utime(expired, (now - 181 * 86_400, now - 181 * 86_400))
        os.utime(recent, (now - 1 * 86_400, now - 1 * 86_400))

        with (
            patch.object(config, "LOG_DIR", self.log_dir),
            patch.object(
                config,
                "HISTORY_RESULTS_DIR",
                self.temp_path / "results",
            ),
            patch.object(config, "FALLBACK_DATA_DIR", self.temp_path / "fallback"),
            patch.object(config, "COMPRESS_AFTER_DAYS", 7),
            patch.object(config, "DELETE_AFTER_DAYS", 180),
            patch.object(cleanup_logs.time, "time", return_value=now),
        ):
            cleanup_logs.main()

        self.assertFalse(source.exists())
        self.assertTrue((self.log_dir / "2026-07-20.jsonl.gz").is_file())
        self.assertFalse(expired.exists())
        self.assertTrue(recent.is_file())
