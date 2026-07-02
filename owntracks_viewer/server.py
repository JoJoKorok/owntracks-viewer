"""HTTP viewer for recent and historical OwnTracks locations."""

from __future__ import annotations

import gzip
import html
import json
import shutil
import ssl
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import auth, config
from .history_search import extract_user_device, parse_payload, run_search


COLORS = [
    "#2563eb",
    "#dc2626",
    "#16a34a",
    "#7c3aed",
    "#ea580c",
    "#0891b2",
    "#be123c",
    "#4f46e5",
]


def color_for_name(name: str) -> str:
    return COLORS[sum(ord(char) for char in name) % len(COLORS)]


def open_log_file(path: Path):
    if path.name.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8")
    return path.open("r", encoding="utf-8")


def recent_files() -> list[Path]:
    files = list(config.LOG_DIR.glob("*.jsonl")) + list(config.LOG_DIR.glob("*.jsonl.gz"))
    return sorted(files, key=lambda p: p.name)[-config.LATEST_SCAN_FILES :]


def format_time(tst) -> str:
    if not isinstance(tst, int):
        return "No timestamp"
    return datetime.fromtimestamp(tst, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def ago(tst) -> str:
    if not isinstance(tst, int):
        return "unknown"

    seconds = max(0, int(time.time()) - tst)
    if seconds < 60:
        return f"{seconds}s ago"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


def mode_label(mode) -> str:
    labels = {
        0: "Quiet mode",
        1: "Manual mode",
        2: "Significant mode",
        3: "Move mode",
    }

    if mode is None:
        return "Not provided"

    try:
        number = int(mode)
        return f"{labels.get(number, 'Unknown mode')} (m={number})"
    except Exception:
        return str(mode)


def load_latest() -> dict[str, dict]:
    devices: dict[str, dict] = {}
    seq = 0

    for path in recent_files():
        try:
            with open_log_file(path) as handle:
                lines = deque(handle, maxlen=config.LATEST_MAX_LINES_PER_FILE)
        except Exception:
            continue

        for line in lines:
            seq += 1

            try:
                record = json.loads(line)
            except Exception:
                continue

            payload = parse_payload(record)
            user, device = extract_user_device(record.get("topic", ""))
            key = f"{user}/{device}"
            devices.setdefault(key, {"latest": None, "last_lwt": None})

            if payload.get("_type") == "lwt":
                devices[key]["last_lwt"] = {"seq": seq, "time": format_time(payload.get("tst"))}
                continue

            if payload.get("_type") != "location":
                continue

            lat = payload.get("lat")
            lon = payload.get("lon")
            tst = payload.get("tst")
            if lat is None or lon is None:
                continue

            devices[key]["latest"] = {
                "lat": lat,
                "lon": lon,
                "tst": tst,
                "time": format_time(tst),
                "ago": ago(tst),
                "acc": payload.get("acc"),
                "batt": payload.get("batt"),
                "conn": payload.get("conn"),
                "mode": mode_label(payload.get("m")),
                "seq": seq,
            }

    return devices


def storage_status() -> dict[str, float | int]:
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    files = list(config.LOG_DIR.glob("*.jsonl")) + list(config.LOG_DIR.glob("*.jsonl.gz"))
    size = 0

    for path in files:
        try:
            size += path.stat().st_size
        except Exception:
            pass

    disk = shutil.disk_usage(str(config.LOG_DIR))
    return {
        "files": len(files),
        "log_size_mb": round(size / 1024 / 1024, 2),
        "free_gb": round(disk.free / 1024 / 1024 / 1024, 2),
        "used_percent": round((disk.used / disk.total) * 100, 1),
    }


def bounds_for(points: list[dict]) -> tuple[float, float, float, float]:
    lats = [float(point["lat"]) for point in points]
    lons = [float(point["lon"]) for point in points]
    min_lat, max_lat = min(lats), max(lats)
    min_lon, max_lon = min(lons), max(lons)

    if min_lat == max_lat:
        min_lat -= 0.005
        max_lat += 0.005
    if min_lon == max_lon:
        min_lon -= 0.005
        max_lon += 0.005

    pad_lat = (max_lat - min_lat) * 0.08
    pad_lon = (max_lon - min_lon) * 0.08
    return min_lat - pad_lat, max_lat + pad_lat, min_lon - pad_lon, max_lon + pad_lon


def project(point: dict, bounds, width: int, height: int) -> tuple[float, float]:
    min_lat, max_lat, min_lon, max_lon = bounds
    lat = float(point["lat"])
    lon = float(point["lon"])
    x = (lon - min_lon) / (max_lon - min_lon) * width
    y = (max_lat - lat) / (max_lat - min_lat) * height
    return x, y


def render_latest_svg(points: list[dict]) -> str:
    if not points:
        return "<div class='empty-map'>No recent coordinates</div>"

    width, height = 1000, 430
    bounds = bounds_for(points)
    markers = []

    for point in points:
        x, y = project(point, bounds, width, height)
        color = point.get("color", "#2563eb")
        name = html.escape(str(point.get("name", "device")))
        markers.append(
            f"<g><circle cx='{x:.1f}' cy='{y:.1f}' r='10' fill='{color}' />"
            f"<circle cx='{x:.1f}' cy='{y:.1f}' r='18' fill='{color}' opacity='.16' />"
            f"<text x='{min(x + 16, width - 160):.1f}' y='{max(y - 12, 24):.1f}'>{name}</text></g>"
        )

    return (
        "<svg class='map-svg' viewBox='0 0 1000 430' role='img' "
        "aria-label='Latest OwnTracks positions'>"
        "<rect width='1000' height='430' fill='#eef2f7' />"
        "<path d='M0 86H1000M0 172H1000M0 258H1000M0 344H1000"
        "M200 0V430M400 0V430M600 0V430M800 0V430' "
        "stroke='#d8dee8' stroke-width='1' />"
        + "".join(markers)
        + "</svg>"
    )


def render_route_svg(points: list[dict], stops: list[dict]) -> str:
    all_points = points + stops
    if not all_points:
        return "<div class='empty-map'>No points in range</div>"

    width, height = 1000, 520
    bounds = bounds_for(all_points)
    polyline = " ".join(
        f"{x:.1f},{y:.1f}" for x, y in (project(point, bounds, width, height) for point in points)
    )

    stop_nodes = []
    for stop in stops:
        x, y = project(stop, bounds, width, height)
        stop_nodes.append(
            f"<g><circle cx='{x:.1f}' cy='{y:.1f}' r='22' fill='#dc2626' opacity='.16' />"
            f"<circle cx='{x:.1f}' cy='{y:.1f}' r='6' fill='#dc2626' />"
            f"<title>{html.escape(str(stop.get('duration_minutes', 0)))} minutes</title></g>"
        )

    endpoint_nodes = ""
    if points:
        sx, sy = project(points[0], bounds, width, height)
        ex, ey = project(points[-1], bounds, width, height)
        endpoint_nodes = (
            f"<circle cx='{sx:.1f}' cy='{sy:.1f}' r='8' fill='#16a34a'><title>Start</title></circle>"
            f"<circle cx='{ex:.1f}' cy='{ey:.1f}' r='8' fill='#dc2626'><title>End</title></circle>"
        )

    return (
        "<svg class='map-svg route' viewBox='0 0 1000 520' role='img' "
        "aria-label='OwnTracks route history'>"
        "<rect width='1000' height='520' fill='#eef2f7' />"
        "<path d='M0 104H1000M0 208H1000M0 312H1000M0 416H1000"
        "M200 0V520M400 0V520M600 0V520M800 0V520' "
        "stroke='#d8dee8' stroke-width='1' />"
        f"<polyline points='{polyline}' fill='none' stroke='#2563eb' stroke-width='4' "
        "stroke-linecap='round' stroke-linejoin='round' />"
        + "".join(stop_nodes)
        + endpoint_nodes
        + "</svg>"
    )


def page_shell(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
:root {{
  color-scheme: light;
  --bg: #f5f7fb;
  --panel: #ffffff;
  --line: #d9e0ea;
  --text: #111827;
  --muted: #5b6472;
  --blue: #2563eb;
  --green: #166534;
  --red: #991b1b;
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; font-family: system-ui, -apple-system, Segoe UI, sans-serif; background: var(--bg); color: var(--text); }}
header {{ background: var(--panel); border-bottom: 1px solid var(--line); padding: 14px 16px; }}
header h1 {{ margin: 0; font-size: 1.18rem; letter-spacing: 0; }}
header p {{ margin: 4px 0 0; color: var(--muted); }}
main {{ max-width: 1120px; margin: 0 auto; padding: 14px; }}
.map-wrap {{ border: 1px solid var(--line); background: var(--panel); border-radius: 8px; overflow: hidden; margin-bottom: 14px; }}
.map-svg {{ display: block; width: 100%; min-height: 300px; }}
.map-svg text {{ font-size: 18px; font-weight: 800; fill: #1f2937; paint-order: stroke; stroke: white; stroke-width: 4px; }}
.empty-map {{ min-height: 260px; display: grid; place-items: center; color: var(--muted); font-weight: 800; }}
.cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 12px; }}
.card {{ background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 14px; }}
.top {{ display: flex; justify-content: space-between; gap: 10px; align-items: start; }}
.top h2, .card h2 {{ margin: 0; font-size: 1rem; letter-spacing: 0; }}
.top p, .card p {{ margin: 6px 0 0; color: var(--muted); }}
.badge {{ padding: 5px 8px; border-radius: 8px; font-size: .75rem; font-weight: 800; white-space: nowrap; }}
.ok {{ background: #dcfce7; color: var(--green); }}
.warn {{ background: #fee2e2; color: var(--red); }}
.neutral {{ background: #e5e7eb; color: #374151; }}
.grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 9px; margin: 12px 0; }}
.grid span {{ display: block; color: var(--muted); font-size: .75rem; font-weight: 800; }}
.grid b {{ overflow-wrap: anywhere; }}
a, button {{ display: inline-block; background: var(--blue); color: white; border: 0; text-decoration: none; padding: 9px 11px; border-radius: 8px; font-weight: 800; font-size: .95rem; cursor: pointer; }}
.secondary {{ background: #697386; }}
.link-row {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }}
label {{ display: block; color: var(--muted); font-size: .78rem; font-weight: 800; margin-bottom: 4px; }}
input, select {{ width: 100%; padding: 10px; border: 1px solid #c8d0dc; border-radius: 8px; font-size: 1rem; background: white; }}
form h3 {{ margin: 16px 0 8px; }}
.form-actions {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }}
.notice {{ background: #eff6ff; border: 1px solid #bfdbfe; color: #1e3a8a; border-radius: 8px; padding: 10px; margin-bottom: 12px; font-weight: 700; }}
@media (max-width: 700px) {{
  main {{ padding: 10px; }}
  .grid {{ grid-template-columns: 1fr; }}
  .top {{ display: block; }}
  .badge {{ margin-top: 8px; }}
}}
</style>
</head>
<body>
<header>
  <h1>OwnTracks Viewer</h1>
  <p>{html.escape(title)}</p>
</header>
<main>
{body}
</main>
</body>
</html>"""


def render_page() -> str:
    devices = load_latest()
    storage = storage_status()
    cards = []
    map_points = []

    for key, item in sorted(devices.items()):
        latest = item.get("latest")
        lwt = item.get("last_lwt")
        status = "No location"
        badge = "neutral"
        safe_key = html.escape(key)

        if latest and lwt and lwt["seq"] > latest["seq"]:
            status = "Reached LWT / disconnected"
            badge = "warn"
        elif latest and lwt:
            status = "Recovered after LWT"
            badge = "ok"
        elif latest:
            status = "Active"
            badge = "ok"

        if latest:
            user_color = color_for_name(key)
            point = dict(latest, name=key, color=user_color)
            map_points.append(point)
            lat = html.escape(str(latest["lat"]))
            lon = html.escape(str(latest["lon"]))
            cards.append(
                f"""
                <section class="card" style="border-left: 6px solid {user_color};">
                  <div class="top">
                    <div>
                      <h2>{safe_key}</h2>
                      <p>{html.escape(latest["ago"])}</p>
                    </div>
                    <span class="badge {badge}">{html.escape(status)}</span>
                  </div>
                  <div class="grid">
                    <div><span>Time</span><b>{html.escape(latest["time"])}</b></div>
                    <div><span>Accuracy</span><b>{html.escape(str(latest.get("acc", "unknown")))} m</b></div>
                    <div><span>Battery</span><b>{html.escape(str(latest.get("batt", "unknown")))}%</b></div>
                    <div><span>Connection</span><b>{html.escape(str(latest.get("conn", "unknown")))}</b></div>
                    <div><span>Mode</span><b>{html.escape(str(latest.get("mode", "Not provided")))}</b></div>
                    <div><span>Coordinates</span><b>{lat}, {lon}</b></div>
                  </div>
                  <div class="link-row">
                    <a href="https://www.google.com/maps?q={lat},{lon}" target="_blank" rel="noreferrer">Google Maps</a>
                    <a href="https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=17/{lat}/{lon}" target="_blank" rel="noreferrer">OpenStreetMap</a>
                  </div>
                </section>
                """
            )
        else:
            cards.append(f"<section class='card'><h2>{safe_key}</h2><p>No latest location.</p></section>")

    if not cards:
        cards.append("<section class='card'><h2>No data found</h2><p>No recent log data found.</p></section>")

    body = f"""
    <div class="map-wrap">{render_latest_svg(map_points)}</div>
    <div class="cards">{''.join(cards)}</div>
    <section class="card" style="margin-top:12px;">
      <h2>Server storage</h2>
      <p><b>Log/archive files:</b> {storage["files"]}</p>
      <p><b>Log folder size:</b> {storage["log_size_mb"]} MB</p>
      <p><b>Free disk:</b> {storage["free_gb"]} GB</p>
      <p><b>Disk used:</b> {storage["used_percent"]}%</p>
      <div class="link-row"><a href="/">Refresh</a><a href="/history">Search history</a></div>
    </section>
    """
    return page_shell("Latest locations", body)


def render_history_form(message: str = "") -> str:
    devices = sorted(load_latest().keys())
    options = "".join(f'<option value="{html.escape(device)}">{html.escape(device)}</option>' for device in devices)
    msg = f"<p class='notice'>{html.escape(message)}</p>" if message else ""

    body = f"""
    <section class="card">
      <h2>History Search</h2>
      {msg}
      <form method="POST" action="/history">
        <label>Timezone</label>
        <select name="tz_offset" id="tz_offset">
          <option value="0" selected>UTC/GMT +0</option>
          <option value="-240">US Eastern Daylight UTC-4</option>
          <option value="-300">US Eastern Standard UTC-5</option>
          <option value="-420">US Pacific Daylight UTC-7</option>
          <option value="-480">US Pacific Standard UTC-8</option>
        </select>

        <label style="margin-top:12px;">Person/device</label>
        <select name="device" required><option value="">Select one</option>{options}</select>

        <h3>Start time</h3>
        <div class="grid">
          <div><label>Date</label><input name="start_date" type="date" required></div>
          <div><label>Hour</label><input name="start_hour" type="number" min="0" max="23" placeholder="0"></div>
          <div><label>Minute</label><input name="start_minute" type="number" min="0" max="59" placeholder="0"></div>
          <div><label>Second</label><input name="start_second" type="number" min="0" max="59" placeholder="0"></div>
        </div>

        <h3>End time</h3>
        <div class="grid">
          <div><label>Date</label><input name="end_date" type="date" required></div>
          <div><label>Hour</label><input name="end_hour" type="number" min="0" max="23" placeholder="0"></div>
          <div><label>Minute</label><input name="end_minute" type="number" min="0" max="59" placeholder="0"></div>
          <div><label>Second</label><input name="end_second" type="number" min="0" max="59" placeholder="0"></div>
        </div>

        <div class="form-actions">
          <button type="submit">Search history</button>
          <a class="secondary" href="/">Back</a>
        </div>
      </form>
    </section>
    """
    return page_shell("History search", body)


def blank0(value: str | None) -> str:
    value = (value or "").strip()
    return value if value else "0"


def tz_offset_minutes(params) -> int:
    try:
        return int(params.get("tz_offset", ["0"])[0])
    except Exception:
        return 0


def build_iso_with_tz(params, prefix: str) -> str:
    date = params.get(f"{prefix}_date", [""])[0]
    hour = int(blank0(params.get(f"{prefix}_hour", [""])[0]))
    minute = int(blank0(params.get(f"{prefix}_minute", [""])[0]))
    second = int(blank0(params.get(f"{prefix}_second", [""])[0]))

    local_tz = timezone(timedelta(minutes=tz_offset_minutes(params)))
    local_dt = datetime.strptime(date, "%Y-%m-%d").replace(
        hour=hour,
        minute=minute,
        second=second,
        tzinfo=local_tz,
    )
    return local_dt.astimezone(timezone.utc).isoformat()


def validate_range(start_iso: str, end_iso: str) -> None:
    start_dt = datetime.fromisoformat(start_iso)
    end_dt = datetime.fromisoformat(end_iso)

    if end_dt < start_dt:
        raise ValueError("End time cannot be before start time.")

    if end_dt - start_dt > timedelta(days=config.HISTORY_MAX_DAYS):
        raise ValueError(f"History searches are limited to {config.HISTORY_MAX_DAYS} days.")


def render_history_result(result: dict) -> str:
    points = result.get("points", [])
    stops = result.get("stops", [])

    stop_rows = []
    for stop in stops[:20]:
        stop_rows.append(
            "<p>"
            f"<b>{html.escape(str(stop.get('duration_minutes', 0)))} minutes</b> "
            f"{html.escape(str(stop.get('start_time', '')))} to {html.escape(str(stop.get('end_time', '')))} "
            f"at {float(stop.get('lat', 0)):.6f}, {float(stop.get('lon', 0)):.6f}"
            "</p>"
        )

    body = f"""
    <section class="card">
      <h2>History Result</h2>
      <p><b>Device:</b> {html.escape(str(result.get("device", "")))}</p>
      <p><b>Raw points in range:</b> {result.get("raw_points_in_range", 0)}</p>
      <p><b>Displayed points:</b> {result.get("display_points", 0)}</p>
      <p><b>Stops over {int(config.STOP_MIN_SECONDS / 60)} minutes within {int(config.STOP_RADIUS_M)} meters:</b> {result.get("stops_found", 0)}</p>
      <p><b>Files scanned:</b> {result.get("scanned_files", 0)}</p>
      <p><b>Stopped reason:</b> {html.escape(str(result.get("stopped_reason") or "none"))}</p>
      <div class="link-row"><a href="/history">New search</a><a href="/">Latest</a></div>
    </section>
    <div class="map-wrap" style="margin-top:12px;">{render_route_svg(points, stops)}</div>
    <section class="card" style="margin-top:12px;">
      <h2>Stops</h2>
      {''.join(stop_rows) if stop_rows else '<p>No stops found.</p>'}
    </section>
    """
    return page_shell("History result", body)


class Handler(BaseHTTPRequestHandler):
    def send_bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def require_auth(self) -> bool:
        if auth.verify_basic_auth(self.headers.get("Authorization")):
            return True

        body = b"Authentication required\n"
        self.send_response(401)
        self.send_header("WWW-Authenticate", f'Basic realm="{auth.auth_realm()}", charset="UTF-8"')
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return False

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/healthz":
            self.send_bytes(200, b"ok\n", "text/plain; charset=utf-8")
            return

        if not self.require_auth():
            return

        if parsed.path == "/history":
            self.send_bytes(200, render_history_form().encode("utf-8"), "text/html; charset=utf-8")
            return

        if parsed.path != "/":
            self.send_bytes(404, b"Not found\n", "text/plain; charset=utf-8")
            return

        self.send_bytes(200, render_page().encode("utf-8"), "text/html; charset=utf-8")

    def do_POST(self) -> None:
        if not self.require_auth():
            return

        parsed = urlparse(self.path)
        if parsed.path != "/history":
            self.send_bytes(404, b"Not found\n", "text/plain; charset=utf-8")
            return

        try:
            length = min(int(self.headers.get("Content-Length", "0")), 16_384)
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            params = parse_qs(raw)
            device = params.get("device", [""])[0]
            start = build_iso_with_tz(params, "start")
            end = build_iso_with_tz(params, "end")
            validate_range(start, end)
            result = run_search(device, start, end, "web-" + str(int(time.time())))
            body = render_history_result(result)
        except Exception as exc:
            body = render_history_form(f"History search failed: {exc}")

        self.send_bytes(200, body.encode("utf-8"), "text/html; charset=utf-8")

    def log_message(self, fmt, *args) -> None:
        return


def make_server() -> ThreadingHTTPServer:
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    config.HISTORY_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer((config.VIEWER_HOST, config.VIEWER_PORT), Handler)

    if config.VIEWER_TLS:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(
            certfile=str(config.VIEWER_CERT_FILE),
            keyfile=str(config.VIEWER_KEY_FILE),
        )
        server.socket = context.wrap_socket(server.socket, server_side=True)

    return server


def main() -> None:
    scheme = "https" if config.VIEWER_TLS else "http"
    print(f"OwnTracks viewer running on {scheme}://{config.VIEWER_HOST}:{config.VIEWER_PORT}/", flush=True)
    make_server().serve_forever()


if __name__ == "__main__":
    main()
