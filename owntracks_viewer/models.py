"""Typed domain values shared by ingestion, history, and presentation layers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class LocationEvent:
    user: str
    device: str
    lat: float
    lon: float
    tst: int
    time: str
    acc: float | int | None = None
    batt: float | int | None = None
    conn: str | None = None
    mode: int | str | None = None

    @property
    def device_key(self) -> str:
        return f"{self.user}/{self.device}"

    def as_point(self) -> dict[str, Any]:
        return {
            "lat": self.lat,
            "lon": self.lon,
            "tst": self.tst,
            "time": self.time,
            "acc": self.acc,
            "batt": self.batt,
            "conn": self.conn,
            "mode": self.mode,
        }

    @classmethod
    def from_point(cls, device_key: str, point: dict[str, Any]) -> "LocationEvent":
        user, separator, device = device_key.partition("/")
        if not separator:
            user, device = "unknown", device_key
        return cls(
            user=user,
            device=device,
            lat=point["lat"],
            lon=point["lon"],
            tst=point["tst"],
            time=point["time"],
            acc=point.get("acc"),
            batt=point.get("batt"),
            conn=point.get("conn"),
            mode=point.get("mode"),
        )


@dataclass(frozen=True, slots=True)
class DeviceState:
    user: str
    device: str
    latest: LocationEvent | None = None
    last_lwt_tst: int | None = None

    @property
    def key(self) -> str:
        return f"{self.user}/{self.device}"


@dataclass(frozen=True, slots=True)
class Stop:
    lat: float
    lon: float
    start_tst: int
    end_tst: int
    start_time: str
    end_time: str
    duration_seconds: int
    duration_minutes: int
    points: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "lat": self.lat,
            "lon": self.lon,
            "start_tst": self.start_tst,
            "end_tst": self.end_tst,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration_seconds": self.duration_seconds,
            "duration_minutes": self.duration_minutes,
            "points": self.points,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Stop":
        return cls(
            lat=value["lat"],
            lon=value["lon"],
            start_tst=value["start_tst"],
            end_tst=value["end_tst"],
            start_time=value["start_time"],
            end_time=value["end_time"],
            duration_seconds=value["duration_seconds"],
            duration_minutes=value["duration_minutes"],
            points=value["points"],
        )


@dataclass(frozen=True, slots=True)
class HistoryResult:
    device: str
    start: str
    end: str
    raw_points_in_range: int
    display_points: int
    scanned_files: int
    stops_found: int
    stopped_reason: str | None
    points: tuple[LocationEvent, ...] = ()
    stops: tuple[Stop, ...] = ()
    job: str | None = None
    path: str | None = None

    def as_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "device": self.device,
            "start": self.start,
            "end": self.end,
            "raw_points_in_range": self.raw_points_in_range,
            "display_points": self.display_points,
            "scanned_files": self.scanned_files,
            "stops_found": self.stops_found,
            "stopped_reason": self.stopped_reason,
            "points": [point.as_point() for point in self.points],
            "stops": [stop.as_dict() for stop in self.stops],
        }
        if self.job is not None:
            result["job"] = self.job
        if self.path is not None:
            result["path"] = self.path
        return result

    @classmethod
    def from_legacy(
        cls,
        *,
        device: str,
        start: str,
        end: str,
        raw_points_in_range: int,
        scanned_files: int,
        stopped_reason: str | None,
        points: list[dict[str, Any]],
        stops: list[dict[str, Any]],
    ) -> "HistoryResult":
        location_events = tuple(
            LocationEvent.from_point(device, point) for point in points
        )
        stop_values = tuple(Stop.from_dict(stop) for stop in stops)
        return cls(
            device=device,
            start=start,
            end=end,
            raw_points_in_range=raw_points_in_range,
            display_points=len(location_events),
            scanned_files=scanned_files,
            stops_found=len(stop_values),
            stopped_reason=stopped_reason,
            points=location_events,
            stops=stop_values,
        )


@dataclass(frozen=True, slots=True)
class StorageStatus:
    files: int
    log_size_mb: float
    free_gb: float
    used_percent: float

    def as_dict(self) -> dict[str, float | int]:
        return {
            "files": self.files,
            "log_size_mb": self.log_size_mb,
            "free_gb": self.free_gb,
            "used_percent": self.used_percent,
        }
