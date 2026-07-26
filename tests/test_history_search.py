"""Integration characterization tests for bounded history searches."""

from __future__ import annotations

import gzip
import json
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from owntracks_viewer import config, history_search
from tests.support import TemporaryDirectoryTestCase


def location_record(
    *,
    user: str = "alice",
    device: str = "phone",
    timestamp: int,
    latitude: float = 38.9,
    longitude: float = -77.0,
    payload_as_string: bool = True,
) -> dict:
    payload = {
        "_type": "location",
        "tst": timestamp,
        "lat": latitude,
        "lon": longitude,
        "acc": 12,
        "batt": 75,
    }
    return {
        "received_at_utc": "2026-07-25T20:00:00+00:00",
        "topic": f"owntracks/{user}/{device}",
        "payload": json.dumps(payload) if payload_as_string else payload,
    }


class HistoryFileTests(TemporaryDirectoryTestCase):
    def test_files_for_range_selects_overlapping_dates_and_unknown_names(self) -> None:
        for name in (
            "2026-07-23.jsonl",
            "2026-07-24.jsonl.gz",
            "2026-07-25.jsonl",
            "undated.jsonl",
        ):
            (self.temp_path / name).touch()

        with patch.object(config, "LOG_DIR", self.temp_path):
            selected = history_search.files_for_range(
                history_search.parse_dt("2026-07-24T00:00:00Z"),
                history_search.parse_dt("2026-07-25T23:59:59Z"),
            )

        self.assertEqual(
            [path.name for path in selected],
            ["2026-07-24.jsonl.gz", "2026-07-25.jsonl", "undated.jsonl"],
        )

    def test_open_log_reads_plain_and_gzip_files_as_text(self) -> None:
        plain = self.temp_path / "plain.jsonl"
        compressed = self.temp_path / "compressed.jsonl.gz"
        plain.write_text("plain\n", encoding="utf-8")
        with gzip.open(compressed, "wt", encoding="utf-8") as handle:
            handle.write("compressed\n")

        with history_search.open_log(plain) as handle:
            self.assertEqual(handle.read(), "plain\n")
        with history_search.open_log(compressed) as handle:
            self.assertEqual(handle.read(), "compressed\n")


class HistorySearchTests(TemporaryDirectoryTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.log_dir = self.temp_path / "logs"
        self.results_dir = self.temp_path / "results"
        self.log_dir.mkdir()

    def configured_search(self, **overrides):
        defaults = {
            "LOG_DIR": self.log_dir,
            "HISTORY_RESULTS_DIR": self.results_dir,
            "FALLBACK_DATA_DIR": self.temp_path / "fallback",
            "HISTORY_TIMEOUT_SECONDS": 60,
            "HISTORY_MAX_MATCH_POINTS": 100,
            "HISTORY_MAX_PREFILTER_POINTS": 100,
            "HISTORY_MAX_DISPLAY_POINTS": 100,
            "HISTORY_MIN_KEEP_SECONDS": 0,
            "HISTORY_MIN_KEEP_DISTANCE_M": 0.0,
            "STOP_RADIUS_M": 200.0,
            "STOP_MIN_SECONDS": 900,
            "MAX_STOPS": 300,
        }
        defaults.update(overrides)
        stack = ExitStack()
        for name, value in defaults.items():
            stack.enter_context(patch.object(config, name, value))
        return stack

    def write_lines(self, name: str, lines: list[str]) -> Path:
        path = self.log_dir / name
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_filters_records_and_persists_compact_result(self) -> None:
        start_epoch = int(
            history_search.parse_dt("2026-04-01T00:00:00Z").timestamp()
        )
        matching = location_record(timestamp=start_epoch + 60)
        other_device = location_record(
            device="tablet",
            timestamp=start_epoch + 120,
        )
        outside_range = location_record(timestamp=start_epoch - 1)
        non_location = {
            "topic": "owntracks/alice/phone",
            "payload": json.dumps({"_type": "lwt", "tst": start_epoch + 30}),
        }
        self.write_lines(
            "2026-04-01.jsonl",
            [
                "not-json",
                json.dumps(other_device),
                json.dumps(outside_range),
                json.dumps(non_location),
                json.dumps(matching),
            ],
        )

        with self.configured_search():
            result = history_search.run_search(
                "alice/phone",
                "2026-04-01T00:00:00Z",
                "2026-04-01T01:00:00Z",
                "known-job",
            )

        self.assertEqual(result["raw_points_in_range"], 1)
        self.assertEqual(result["display_points"], 1)
        self.assertEqual(result["scanned_files"], 1)
        self.assertIsNone(result["stopped_reason"])
        self.assertEqual(result["points"][0]["tst"], start_epoch + 60)
        self.assertEqual(result["job"], "known-job")

        saved_path = Path(result["path"])
        self.assertTrue(saved_path.is_file())
        saved = json.loads(saved_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["device"], "alice/phone")
        self.assertNotIn("job", saved)
        self.assertNotIn("path", saved)

    def test_stops_at_configured_match_limit(self) -> None:
        start_epoch = int(
            history_search.parse_dt("2026-04-01T00:00:00Z").timestamp()
        )
        timestamps = [start_epoch + 10, start_epoch + 20]
        self.write_lines(
            "2026-04-01.jsonl",
            [
                json.dumps(location_record(timestamp=timestamp))
                for timestamp in timestamps
            ],
        )

        with self.configured_search(HISTORY_MAX_MATCH_POINTS=1):
            result = history_search.run_search(
                "alice/phone",
                "2026-04-01T00:00:00Z",
                "2026-04-01T01:00:00Z",
                "limited-job",
            )

        self.assertEqual(result["raw_points_in_range"], 1)
        self.assertEqual(result["stopped_reason"], "match_limit")
