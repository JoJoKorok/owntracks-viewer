"""Characterization tests for history parsing and sampling primitives."""

from __future__ import annotations

import json
import unittest
from datetime import timezone
from unittest.mock import patch

from owntracks_viewer import history_search
from owntracks_viewer.models import LocationEvent


class PayloadParsingTests(unittest.TestCase):
    def test_returns_mapping_payload_without_copying(self) -> None:
        payload = {"_type": "location", "lat": 40.0}

        self.assertIs(history_search.parse_payload({"payload": payload}), payload)

    def test_decodes_string_payload(self) -> None:
        record = {"payload": '{"_type":"location","lat":40.0}'}

        self.assertEqual(
            history_search.parse_payload(record),
            {"_type": "location", "lat": 40.0},
        )

    def test_invalid_or_unsupported_payload_becomes_empty_mapping(self) -> None:
        for payload in ("not-json", 42, None, ["location"]):
            with self.subTest(payload=payload):
                self.assertEqual(history_search.parse_payload({"payload": payload}), {})


class LocationEventParsingTests(unittest.TestCase):
    def test_parses_valid_location_without_changing_point_shape(self) -> None:
        record = {
            "topic": "owntracks/alice/phone",
            "payload": json.dumps(
                {
                    "_type": "location",
                    "lat": 38.9,
                    "lon": -77.0,
                    "tst": 1_700_000_000,
                    "acc": 8,
                    "batt": 80,
                    "conn": "w",
                    "m": 3,
                }
            ),
        }

        event = history_search.parse_location_event(record)

        self.assertIsInstance(event, LocationEvent)
        self.assertEqual(event.device_key, "alice/phone")
        self.assertEqual(
            event.as_point(),
            {
                "lat": 38.9,
                "lon": -77.0,
                "tst": 1_700_000_000,
                "time": "2023-11-14 22:13:20 UTC",
                "acc": 8,
                "batt": 80,
                "conn": "w",
                "mode": 3,
            },
        )

    def test_rejects_non_location_and_incomplete_records(self) -> None:
        records = (
            {"topic": "owntracks/a/b", "payload": {"_type": "lwt"}},
            {
                "topic": "owntracks/a/b",
                "payload": {"_type": "location", "lat": 1, "tst": 2},
            },
            {
                "topic": "owntracks/a/b",
                "payload": {
                    "_type": "location",
                    "lat": 1,
                    "lon": 2,
                    "tst": "2",
                },
            },
        )

        for record in records:
            with self.subTest(record=record):
                self.assertIsNone(history_search.parse_location_event(record))


class TopicAndTimeParsingTests(unittest.TestCase):
    def test_extracts_user_and_device_from_owntracks_topic(self) -> None:
        self.assertEqual(
            history_search.extract_user_device("/owntracks/alice/phone/event"),
            ("alice", "phone"),
        )

    def test_unknown_topic_uses_unknown_components(self) -> None:
        for topic in ("", "owntracks/alice", "other/alice/phone"):
            with self.subTest(topic=topic):
                self.assertEqual(
                    history_search.extract_user_device(topic),
                    ("unknown", "unknown"),
                )

    def test_parse_datetime_normalizes_offset_and_zulu_to_utc(self) -> None:
        offset = history_search.parse_dt("2026-07-25T16:30:00-04:00")
        zulu = history_search.parse_dt("2026-07-25T20:30:00Z")

        self.assertEqual(offset, zulu)
        self.assertIs(offset.tzinfo, timezone.utc)


class DistanceRetentionTests(unittest.TestCase):
    def test_distance_is_zero_for_same_coordinates(self) -> None:
        point = {"lat": 38.9, "lon": -77.0}

        self.assertEqual(history_search.simple_distance_m(point, point), 0.0)

    def test_distance_uses_local_equirectangular_approximation(self) -> None:
        origin = {"lat": 0.0, "lon": 0.0}
        one_degree_east = {"lat": 0.0, "lon": 1.0}

        self.assertAlmostEqual(
            history_search.simple_distance_m(origin, one_degree_east),
            111_194.9,
            delta=1.0,
        )

    def test_first_point_is_always_retained(self) -> None:
        self.assertTrue(
            history_search.should_keep_stream_point(
                None,
                {"lat": 1.0, "lon": 2.0, "tst": 100},
            )
        )

    @patch.object(history_search.config, "HISTORY_MIN_KEEP_SECONDS", 30)
    @patch.object(history_search.config, "HISTORY_MIN_KEEP_DISTANCE_M", 25.0)
    def test_time_or_distance_threshold_retains_point(self) -> None:
        previous = {"lat": 0.0, "lon": 0.0, "tst": 100}

        self.assertTrue(
            history_search.should_keep_stream_point(
                previous,
                {"lat": 0.0, "lon": 0.0, "tst": 130},
            )
        )
        self.assertTrue(
            history_search.should_keep_stream_point(
                previous,
                {"lat": 0.0, "lon": 0.001, "tst": 101},
            )
        )
        self.assertFalse(
            history_search.should_keep_stream_point(
                previous,
                {"lat": 0.0, "lon": 0.00001, "tst": 101},
            )
        )


class EvenSamplingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.points = [
            {"tst": index, "lat": float(index), "lon": -float(index)}
            for index in range(10)
        ]

    def test_returns_original_list_when_within_limit(self) -> None:
        self.assertIs(history_search.even_sample(self.points, 10), self.points)

    def test_samples_endpoints_and_evenly_spaced_interior(self) -> None:
        sampled = history_search.even_sample(self.points, 4)

        self.assertEqual([point["tst"] for point in sampled], [0, 3, 6, 9])

    def test_two_or_fewer_limit_keeps_endpoints(self) -> None:
        for limit in (0, 1, 2):
            with self.subTest(limit=limit):
                sampled = history_search.even_sample(self.points, limit)
                self.assertEqual([point["tst"] for point in sampled], [0, 9])

    def test_duplicate_sampling_keys_are_removed(self) -> None:
        repeated = [
            {"tst": 1, "lat": 1.0, "lon": 1.0},
            {"tst": 1, "lat": 1.0, "lon": 1.0},
            {"tst": 2, "lat": 2.0, "lon": 2.0},
        ]

        sampled = history_search.even_sample(repeated, 2)

        self.assertEqual([point["tst"] for point in sampled], [1, 2])
