"""Characterization tests for route stop detection."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from owntracks_viewer import history_search
from owntracks_viewer.models import Stop


def point(
    timestamp: int,
    latitude: float = 38.9000,
    longitude: float = -77.0000,
) -> dict:
    return {
        "tst": timestamp,
        "lat": latitude,
        "lon": longitude,
    }


class StopClusterTests(unittest.TestCase):
    def test_start_cluster_captures_first_point(self) -> None:
        cluster = history_search.start_stop_cluster(point(100, 10.0, 20.0))

        self.assertEqual(
            cluster,
            {
                "active": True,
                "sum_lat": 10.0,
                "sum_lon": 20.0,
                "start_tst": 100,
                "end_tst": 100,
                "point_count": 1,
            },
        )

    def test_add_updates_sums_end_time_and_count(self) -> None:
        cluster = history_search.start_stop_cluster(point(100, 10.0, 20.0))

        history_search.add_to_stop_cluster(cluster, point(130, 12.0, 24.0))

        self.assertEqual(cluster["sum_lat"], 22.0)
        self.assertEqual(cluster["sum_lon"], 44.0)
        self.assertEqual(cluster["end_tst"], 130)
        self.assertEqual(cluster["point_count"], 2)
        self.assertEqual(history_search.stop_center(cluster), {"lat": 11.0, "lon": 22.0})


class SaveStopTests(unittest.TestCase):
    @patch.object(history_search.config, "STOP_MIN_SECONDS", 900)
    @patch.object(history_search.config, "MAX_STOPS", 300)
    def test_ignores_missing_single_point_and_short_clusters(self) -> None:
        stops: list[dict] = []

        history_search.save_stop_cluster(None, stops)
        history_search.save_stop_cluster(
            history_search.start_stop_cluster(point(100)),
            stops,
        )
        cluster = history_search.start_stop_cluster(point(100))
        history_search.add_to_stop_cluster(cluster, point(200))
        history_search.save_stop_cluster(cluster, stops)

        self.assertEqual(stops, [])

    @patch.object(history_search.config, "STOP_MIN_SECONDS", 900)
    @patch.object(history_search.config, "MAX_STOPS", 300)
    def test_exit_timestamp_controls_duration_and_saved_center(self) -> None:
        cluster = history_search.start_stop_cluster(point(100, 10.0, 20.0))
        history_search.add_to_stop_cluster(cluster, point(200, 12.0, 24.0))
        stops: list[dict] = []

        history_search.save_stop_cluster(cluster, stops, exit_tst=1_100)

        self.assertEqual(len(stops), 1)
        saved = stops[0]
        self.assertEqual(saved["lat"], 11.0)
        self.assertEqual(saved["lon"], 22.0)
        self.assertEqual(saved["start_tst"], 100)
        self.assertEqual(saved["end_tst"], 1_100)
        self.assertEqual(saved["duration_seconds"], 1_000)
        self.assertEqual(saved["duration_minutes"], 16)
        self.assertEqual(saved["points"], 2)

    @patch.object(history_search.config, "STOP_MIN_SECONDS", 900)
    def test_cluster_boundary_builds_typed_stop_with_legacy_shape(self) -> None:
        cluster = history_search.start_stop_cluster(point(100, 10.0, 20.0))
        history_search.add_to_stop_cluster(cluster, point(200, 12.0, 24.0))

        stop = history_search.stop_from_cluster(cluster, exit_tst=1_100)

        self.assertIsInstance(stop, Stop)
        self.assertEqual(
            stop.as_dict(),
            {
                "lat": 11.0,
                "lon": 22.0,
                "start_tst": 100,
                "end_tst": 1_100,
                "start_time": "1970-01-01 00:01:40 UTC",
                "end_time": "1970-01-01 00:18:20 UTC",
                "duration_seconds": 1_000,
                "duration_minutes": 16,
                "points": 2,
            },
        )

    @patch.object(history_search.config, "STOP_MIN_SECONDS", 0)
    @patch.object(history_search.config, "MAX_STOPS", 1)
    def test_maximum_stop_count_prevents_append(self) -> None:
        existing = [{"lat": 1.0, "lon": 1.0}]
        cluster = history_search.start_stop_cluster(point(100))
        history_search.add_to_stop_cluster(cluster, point(200))

        history_search.save_stop_cluster(cluster, existing)

        self.assertEqual(existing, [{"lat": 1.0, "lon": 1.0}])


class StopDetectionFlowTests(unittest.TestCase):
    @patch.object(history_search.config, "STOP_RADIUS_M", 200.0)
    @patch.object(history_search.config, "STOP_MIN_SECONDS", 0)
    @patch.object(history_search.config, "MAX_STOPS", 300)
    def test_nearby_point_extends_active_cluster(self) -> None:
        cluster = history_search.start_stop_cluster(point(100))
        stops: list[dict] = []

        returned = history_search.process_stop_detection(
            cluster,
            point(200, 38.9005, -77.0005),
            stops,
        )

        self.assertIs(returned, cluster)
        self.assertEqual(cluster["point_count"], 2)
        self.assertEqual(stops, [])

    @patch.object(history_search.config, "STOP_RADIUS_M", 200.0)
    @patch.object(history_search.config, "STOP_MIN_SECONDS", 900)
    @patch.object(history_search.config, "MAX_STOPS", 300)
    def test_distant_point_saves_old_cluster_and_starts_new_one(self) -> None:
        cluster = history_search.start_stop_cluster(point(100))
        history_search.add_to_stop_cluster(cluster, point(1_000))
        stops: list[dict] = []
        departure = point(1_100, 39.0, -77.0)

        replacement = history_search.process_stop_detection(
            cluster,
            departure,
            stops,
        )

        self.assertEqual(len(stops), 1)
        self.assertEqual(stops[0]["end_tst"], 1_100)
        self.assertEqual(replacement["start_tst"], 1_100)
        self.assertEqual(replacement["point_count"], 1)
