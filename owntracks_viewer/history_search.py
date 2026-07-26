"""Search OwnTracks logs and write compact route JSON."""

from __future__ import annotations

import argparse
import gzip
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config
from .models import HistoryResult, LocationEvent, Stop


def open_log(path: Path):
    if path.name.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8")
    return path.open("r", encoding="utf-8")


def parse_payload(record: dict[str, Any]) -> dict[str, Any]:
    payload = record.get("payload")
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, str):
        try:
            return json.loads(payload)
        except Exception:
            return {}
    return {}


def extract_user_device(topic: str) -> tuple[str, str]:
    parts = topic.strip("/").split("/")
    if len(parts) >= 3 and parts[0] == "owntracks":
        return parts[1], parts[2]
    return "unknown", "unknown"


def parse_dt(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def file_date(path: Path):
    try:
        return datetime.strptime(path.name[:10], "%Y-%m-%d").date()
    except Exception:
        return None


def files_for_range(start: datetime, end: datetime) -> list[Path]:
    files = list(config.LOG_DIR.glob("*.jsonl")) + list(config.LOG_DIR.glob("*.jsonl.gz"))
    selected = []
    for path in files:
        date = file_date(path)
        if date is None or start.date() <= date <= end.date():
            selected.append(path)
    return sorted(selected, key=lambda p: p.name)


def fmt_time(tst: int) -> str:
    return datetime.fromtimestamp(tst, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def parse_location_event(record: dict[str, Any]) -> LocationEvent | None:
    """Parse a valid OwnTracks location record into the domain model."""
    payload = parse_payload(record)
    if payload.get("_type") != "location":
        return None

    tst = payload.get("tst")
    lat = payload.get("lat")
    lon = payload.get("lon")
    if not isinstance(tst, int) or lat is None or lon is None:
        return None

    user, device = extract_user_device(record.get("topic", ""))
    return LocationEvent(
        user=user,
        device=device,
        lat=lat,
        lon=lon,
        tst=tst,
        time=fmt_time(tst),
        acc=payload.get("acc"),
        batt=payload.get("batt"),
        conn=payload.get("conn"),
        mode=payload.get("m"),
    )


def simple_distance_m(a: dict[str, Any], b: dict[str, Any]) -> float:
    lat1 = math.radians(float(a["lat"]))
    lat2 = math.radians(float(b["lat"]))
    dlat = lat2 - lat1
    dlon = math.radians(float(b["lon"]) - float(a["lon"]))
    x = dlon * math.cos((lat1 + lat2) / 2)
    return 6371000 * math.hypot(x, dlat)


def should_keep_stream_point(last_kept: dict[str, Any] | None, point: dict[str, Any]) -> bool:
    if last_kept is None:
        return True

    t1 = last_kept.get("tst")
    t2 = point.get("tst")
    if isinstance(t1, int) and isinstance(t2, int):
        if abs(t2 - t1) >= config.HISTORY_MIN_KEEP_SECONDS:
            return True

    return simple_distance_m(last_kept, point) >= config.HISTORY_MIN_KEEP_DISTANCE_M


def even_sample(points: list[dict[str, Any]], max_points: int) -> list[dict[str, Any]]:
    if len(points) <= max_points:
        return points
    if max_points <= 2:
        return [points[0], points[-1]]

    step = (len(points) - 1) / (max_points - 1)
    sampled = [points[round(i * step)] for i in range(max_points)]

    final = []
    seen = set()
    for point in sampled:
        key = (point.get("tst"), point.get("lat"), point.get("lon"))
        if key not in seen:
            final.append(point)
            seen.add(key)
    return final


def stop_center(cluster: dict[str, Any]) -> dict[str, Any]:
    return {
        "lat": cluster["sum_lat"] / cluster["point_count"],
        "lon": cluster["sum_lon"] / cluster["point_count"],
    }


def start_stop_cluster(point: dict[str, Any]) -> dict[str, Any]:
    return {
        "active": True,
        "sum_lat": float(point["lat"]),
        "sum_lon": float(point["lon"]),
        "start_tst": int(point["tst"]),
        "end_tst": int(point["tst"]),
        "point_count": 1,
    }


def add_to_stop_cluster(cluster: dict[str, Any], point: dict[str, Any]) -> None:
    cluster["sum_lat"] += float(point["lat"])
    cluster["sum_lon"] += float(point["lon"])
    cluster["end_tst"] = int(point["tst"])
    cluster["point_count"] += 1


def stop_from_cluster(
    cluster: dict[str, Any] | None,
    exit_tst: int | None = None,
) -> Stop | None:
    if not cluster or cluster.get("point_count", 0) <= 1:
        return None

    effective_end = int(exit_tst or cluster["end_tst"])
    duration = effective_end - int(cluster["start_tst"])
    if duration < config.STOP_MIN_SECONDS:
        return None

    lat = cluster["sum_lat"] / cluster["point_count"]
    lon = cluster["sum_lon"] / cluster["point_count"]
    return Stop(
        lat=lat,
        lon=lon,
        start_tst=int(cluster["start_tst"]),
        end_tst=effective_end,
        start_time=fmt_time(int(cluster["start_tst"])),
        end_time=fmt_time(effective_end),
        duration_seconds=duration,
        duration_minutes=duration // 60,
        points=int(cluster["point_count"]),
    )


def save_stop_cluster(
    cluster: dict[str, Any] | None,
    stops: list[dict[str, Any]],
    exit_tst: int | None = None,
) -> None:
    if len(stops) >= config.MAX_STOPS:
        return

    stop = stop_from_cluster(cluster, exit_tst)
    if stop is not None:
        stops.append(stop.as_dict())


def process_stop_detection(
    cluster: dict[str, Any] | None,
    point: dict[str, Any],
    stops: list[dict[str, Any]],
) -> dict[str, Any]:
    if cluster is None:
        return start_stop_cluster(point)

    if simple_distance_m(stop_center(cluster), point) <= config.STOP_RADIUS_M:
        add_to_stop_cluster(cluster, point)
        return cluster

    save_stop_cluster(cluster, stops, int(point["tst"]))
    return start_stop_cluster(point)


def run_search(device: str, start_text: str, end_text: str, job: str | None = None) -> dict[str, Any]:
    config.ensure_runtime_dirs()
    start = parse_dt(start_text)
    end = parse_dt(end_text)

    if end < start:
        raise ValueError("End time cannot be before start time.")

    start_epoch = int(start.timestamp())
    end_epoch = int(end.timestamp())
    matched: list[dict[str, Any]] = []
    stops: list[dict[str, Any]] = []
    last_kept = None
    stop_cluster = None
    scanned_files = 0
    deadline = time.time() + config.HISTORY_TIMEOUT_SECONDS
    stopped_reason = None

    for path in files_for_range(start, end):
        scanned_files += 1

        if time.time() > deadline:
            stopped_reason = "time_limit"
            break

        try:
            with open_log(path) as handle:
                for line in handle:
                    if time.time() > deadline:
                        stopped_reason = "time_limit"
                        break

                    try:
                        record = json.loads(line)
                    except Exception:
                        continue

                    event = parse_location_event(record)
                    if event is None or event.device_key != device:
                        continue

                    if not (start_epoch <= event.tst <= end_epoch):
                        continue

                    point = event.as_point()

                    stop_cluster = process_stop_detection(stop_cluster, point, stops)

                    if should_keep_stream_point(last_kept, point):
                        matched.append(point)
                        last_kept = point

                    if len(matched) >= config.HISTORY_MAX_MATCH_POINTS:
                        stopped_reason = "match_limit"
                        break

            if stopped_reason:
                break
        except Exception:
            continue

    save_stop_cluster(stop_cluster, stops)
    matched.sort(key=lambda p: p["tst"])
    prefiltered = even_sample(matched, config.HISTORY_MAX_PREFILTER_POINTS)
    display = even_sample(prefiltered, config.HISTORY_MAX_DISPLAY_POINTS)

    result = HistoryResult.from_legacy(
        device=device,
        start=start.isoformat(),
        end=end.isoformat(),
        raw_points_in_range=len(matched),
        scanned_files=scanned_files,
        stopped_reason=stopped_reason,
        points=display,
        stops=stops,
    ).as_dict()

    config.HISTORY_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    job_name = job or str(int(time.time()))
    out = config.HISTORY_RESULTS_DIR / f"{job_name}.json"
    out.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    result["job"] = job_name
    result["path"] = str(out)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", required=True, help='Example: "user/device"')
    parser.add_argument("--start", required=True, help="UTC ISO time, e.g. 2026-05-29T00:00:00+00:00")
    parser.add_argument("--end", required=True, help="UTC ISO time, e.g. 2026-05-31T23:59:59+00:00")
    parser.add_argument("--job", default=str(int(time.time())))
    args = parser.parse_args()

    result = run_search(args.device, args.start, args.end, args.job)
    print(result["path"])
    print(json.dumps({k: v for k, v in result.items() if k not in {"points", "stops"}}, indent=2))


if __name__ == "__main__":
    main()
