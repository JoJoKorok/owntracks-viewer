"""Focused tests for typed domain values."""

from __future__ import annotations

import unittest
from dataclasses import FrozenInstanceError

from owntracks_viewer.models import (
    DeviceState,
    HistoryResult,
    LocationEvent,
    Stop,
    StorageStatus,
)


class DomainModelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.location = LocationEvent(
            user="alice",
            device="phone",
            lat=38.9,
            lon=-77.0,
            tst=1_700_000_000,
            time="2023-11-14 22:13:20 UTC",
            acc=8,
            batt=80,
            conn="w",
            mode=3,
        )

    def test_location_and_device_state_expose_stable_identity(self) -> None:
        state = DeviceState(
            user="alice",
            device="phone",
            latest=self.location,
            last_lwt_tst=1_700_000_100,
        )

        self.assertEqual(self.location.device_key, "alice/phone")
        self.assertEqual(state.key, "alice/phone")
        self.assertIs(state.latest, self.location)
        self.assertEqual(
            self.location.as_point(),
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

    def test_history_result_serializes_existing_output_shape(self) -> None:
        stop = Stop(
            lat=38.9,
            lon=-77.0,
            start_tst=100,
            end_tst=1_000,
            start_time="start",
            end_time="end",
            duration_seconds=900,
            duration_minutes=15,
            points=4,
        )
        result = HistoryResult(
            device="alice/phone",
            start="start",
            end="end",
            raw_points_in_range=1,
            display_points=1,
            scanned_files=2,
            stops_found=1,
            stopped_reason=None,
            points=(self.location,),
            stops=(stop,),
            job="job-1",
            path="/tmp/job-1.json",
        ).as_dict()

        self.assertEqual(result["points"], [self.location.as_point()])
        self.assertEqual(result["stops"], [stop.as_dict()])
        self.assertEqual(result["job"], "job-1")
        self.assertEqual(result["path"], "/tmp/job-1.json")

    def test_history_result_adapts_legacy_boundary_without_shape_change(self) -> None:
        point = self.location.as_point()
        stop = {
            "lat": 38.9,
            "lon": -77.0,
            "start_tst": 100,
            "end_tst": 1_000,
            "start_time": "start",
            "end_time": "end",
            "duration_seconds": 900,
            "duration_minutes": 15,
            "points": 4,
        }

        result = HistoryResult.from_legacy(
            device="alice/phone",
            start="start",
            end="end",
            raw_points_in_range=1,
            scanned_files=2,
            stopped_reason=None,
            points=[point],
            stops=[stop],
        ).as_dict()

        self.assertEqual(result["points"], [point])
        self.assertEqual(result["stops"], [stop])
        self.assertEqual(result["display_points"], 1)
        self.assertEqual(result["stops_found"], 1)

    def test_storage_status_serializes_numeric_summary(self) -> None:
        status = StorageStatus(
            files=3,
            log_size_mb=1.25,
            free_gb=20.5,
            used_percent=50.0,
        )

        self.assertEqual(
            status.as_dict(),
            {
                "files": 3,
                "log_size_mb": 1.25,
                "free_gb": 20.5,
                "used_percent": 50.0,
            },
        )

    def test_models_are_frozen_and_slotted(self) -> None:
        with self.assertRaises(FrozenInstanceError):
            self.location.lat = 0
        for value in (
            self.location,
            DeviceState("alice", "phone"),
            StorageStatus(0, 0.0, 0.0, 0.0),
        ):
            self.assertFalse(hasattr(value, "__dict__"))
