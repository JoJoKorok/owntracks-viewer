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
from .models import StorageStatus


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
    return StorageStatus(
        files=len(files),
        log_size_mb=round(size / 1024 / 1024, 2),
        free_gb=round(disk.free / 1024 / 1024 / 1024, 2),
        used_percent=round((disk.used / disk.total) * 100, 1),
    ).as_dict()


def render_map_payload(data: dict) -> str:
    return html.escape(json.dumps(data, ensure_ascii=False), quote=True)


def render_latest_svg(points: list[dict]) -> str:
    if not points:
        return "<div class='empty-map'>No recent coordinates</div>"

    map_points = []
    for point in points:
        map_points.append(
            {
                "lat": point.get("lat"),
                "lon": point.get("lon"),
                "name": point.get("name", "device"),
                "color": point.get("color", "#2563eb"),
                "time": point.get("time", ""),
                "ago": point.get("ago", ""),
            }
        )

    payload = render_map_payload({"kind": "latest", "points": map_points})
    return (
        "<div class='ot-map' tabindex='0' role='application' "
        "aria-label='Interactive latest OwnTracks map' "
        "style='--map-height: 430px;' data-map='" + payload + "'>"
        "<div class='map-tiles' aria-hidden='true'></div>"
        "<svg class='map-overlay' aria-hidden='true'></svg>"
        "<div class='map-controls' aria-label='Map zoom controls'>"
        "<button type='button' data-map-zoom='in' title='Zoom in' aria-label='Zoom in'>+</button>"
        "<button type='button' data-map-zoom='out' title='Zoom out' aria-label='Zoom out'>-</button>"
        "</div>"
        "<div class='map-credit'><a href='https://www.openstreetmap.org/copyright' target='_blank' rel='noreferrer'>Map data &copy; OpenStreetMap contributors</a></div>"
        "</div>"
    )


def render_route_svg(points: list[dict], stops: list[dict]) -> str:
    all_points = points + stops
    if not all_points:
        return "<div class='empty-map'>No points in range</div>"

    payload = render_map_payload(
        {
            "kind": "route",
            "points": points,
            "stops": stops,
        }
    )
    return (
        "<div class='ot-map' tabindex='0' role='application' "
        "aria-label='Interactive OwnTracks history map' "
        "style='--map-height: 520px;' data-map='" + payload + "'>"
        "<div class='map-tiles' aria-hidden='true'></div>"
        "<svg class='map-overlay' aria-hidden='true'></svg>"
        "<div class='map-controls' aria-label='Map zoom controls'>"
        "<button type='button' data-map-zoom='in' title='Zoom in' aria-label='Zoom in'>+</button>"
        "<button type='button' data-map-zoom='out' title='Zoom out' aria-label='Zoom out'>-</button>"
        "</div>"
        "<div class='map-credit'><a href='https://www.openstreetmap.org/copyright' target='_blank' rel='noreferrer'>Map data &copy; OpenStreetMap contributors</a></div>"
        "</div>"
    )



MAP_SCRIPT = """
<script>
(() => {
  const TILE_SIZE = 256;
  const MIN_ZOOM = 2;
  const MAX_ZOOM = 19;

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  function escapeText(value) {
    return String(value ?? '').replace(/[&<>"']/g, char => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[char]));
  }

  function mercator(lat, lon) {
    const safeLat = clamp(Number(lat), -85.05112878, 85.05112878);
    const safeLon = Number(lon);
    const sinLat = Math.sin(safeLat * Math.PI / 180);
    return {
      x: (safeLon + 180) / 360,
      y: 0.5 - Math.log((1 + sinLat) / (1 - sinLat)) / (4 * Math.PI)
    };
  }

  function allMapPoints(data) {
    return [...(data.points || []), ...(data.stops || [])]
      .filter(point => Number.isFinite(Number(point.lat)) && Number.isFinite(Number(point.lon)));
  }

  function fitView(data, width, height) {
    const coords = allMapPoints(data).map(point => mercator(point.lat, point.lon));
    if (!coords.length) {
      return { center: mercator(38.9, -77.0), zoom: 10 };
    }

    let minX = Math.min(...coords.map(point => point.x));
    let maxX = Math.max(...coords.map(point => point.x));
    let minY = Math.min(...coords.map(point => point.y));
    let maxY = Math.max(...coords.map(point => point.y));
    const spanX = Math.max(maxX - minX, 0.000001);
    const spanY = Math.max(maxY - minY, 0.000001);
    let zoom = MIN_ZOOM;

    for (let candidate = 16; candidate >= MIN_ZOOM; candidate -= 1) {
      const world = TILE_SIZE * 2 ** candidate;
      if (spanX * world <= width * 0.72 && spanY * world <= height * 0.72) {
        zoom = candidate;
        break;
      }
    }

    return {
      center: { x: (minX + maxX) / 2, y: (minY + maxY) / 2 },
      zoom
    };
  }

  class TileMap {
    constructor(el) {
      this.el = el;
      this.tilesEl = el.querySelector('.map-tiles');
      this.overlay = el.querySelector('.map-overlay');
      this.data = JSON.parse(el.dataset.map || '{}');
      this.drag = null;
      this.tileKeys = new Set();
      const rect = el.getBoundingClientRect();
      const initial = fitView(this.data, Math.max(1, rect.width), Math.max(1, rect.height));
      this.center = initial.center;
      this.zoom = initial.zoom;
      this.bind();
      this.render();
    }

    get size() {
      return {
        width: Math.max(1, this.el.clientWidth),
        height: Math.max(1, this.el.clientHeight)
      };
    }

    world() {
      return TILE_SIZE * 2 ** this.zoom;
    }

    origin() {
      const size = this.size;
      const world = this.world();
      return {
        x: this.center.x * world - size.width / 2,
        y: this.center.y * world - size.height / 2
      };
    }

    project(point) {
      const coord = mercator(point.lat, point.lon);
      const origin = this.origin();
      const world = this.world();
      return {
        x: coord.x * world - origin.x,
        y: coord.y * world - origin.y
      };
    }

    zoomAt(delta, clientX, clientY) {
      const nextZoom = clamp(this.zoom + delta, MIN_ZOOM, MAX_ZOOM);
      if (nextZoom === this.zoom) return;

      const rect = this.el.getBoundingClientRect();
      const px = clientX == null ? rect.width / 2 : clientX - rect.left;
      const py = clientY == null ? rect.height / 2 : clientY - rect.top;
      const currentWorld = this.world();
      const origin = this.origin();
      const focus = {
        x: (origin.x + px) / currentWorld,
        y: (origin.y + py) / currentWorld
      };

      this.zoom = nextZoom;
      const nextWorld = this.world();
      this.center = {
        x: (focus.x * nextWorld - px + rect.width / 2) / nextWorld,
        y: clamp((focus.y * nextWorld - py + rect.height / 2) / nextWorld, 0, 1)
      };
      this.render();
    }

    panBy(dx, dy) {
      const world = this.world();
      this.center = {
        x: this.center.x - dx / world,
        y: clamp(this.center.y - dy / world, 0, 1)
      };
      this.render();
    }

    bind() {
      this.el.addEventListener('wheel', event => {
        event.preventDefault();
        this.zoomAt(event.deltaY < 0 ? 1 : -1, event.clientX, event.clientY);
      }, { passive: false });

      this.el.addEventListener('pointerdown', event => {
        if (event.target.closest('button')) return;
        this.drag = { x: event.clientX, y: event.clientY };
        this.el.classList.add('dragging');
        this.el.setPointerCapture(event.pointerId);
      });

      this.el.addEventListener('pointermove', event => {
        if (!this.drag) return;
        const dx = event.clientX - this.drag.x;
        const dy = event.clientY - this.drag.y;
        this.drag = { x: event.clientX, y: event.clientY };
        this.panBy(dx, dy);
      });

      const endDrag = event => {
        this.drag = null;
        this.el.classList.remove('dragging');
        if (this.el.hasPointerCapture(event.pointerId)) {
          this.el.releasePointerCapture(event.pointerId);
        }
      };
      this.el.addEventListener('pointerup', endDrag);
      this.el.addEventListener('pointercancel', endDrag);

      this.el.querySelector('[data-map-zoom="in"]').addEventListener('click', () => this.zoomAt(1));
      this.el.querySelector('[data-map-zoom="out"]').addEventListener('click', () => this.zoomAt(-1));
      window.addEventListener('resize', () => this.render());
    }

    renderTiles() {
      const size = this.size;
      const origin = this.origin();
      const tilesPerAxis = 2 ** this.zoom;
      const startX = Math.floor(origin.x / TILE_SIZE) - 1;
      const endX = Math.floor((origin.x + size.width) / TILE_SIZE) + 1;
      const startY = Math.floor(origin.y / TILE_SIZE) - 1;
      const endY = Math.floor((origin.y + size.height) / TILE_SIZE) + 1;
      const nextKeys = new Set();
      const fragments = [];

      for (let tileX = startX; tileX <= endX; tileX += 1) {
        const wrappedX = ((tileX % tilesPerAxis) + tilesPerAxis) % tilesPerAxis;
        const x = tileX * TILE_SIZE - origin.x;
        for (let tileY = startY; tileY <= endY; tileY += 1) {
          if (tileY < 0 || tileY >= tilesPerAxis) continue;
          const y = tileY * TILE_SIZE - origin.y;
          const src = `https://tile.openstreetmap.org/${this.zoom}/${wrappedX}/${tileY}.png`;
          nextKeys.add(src);
          fragments.push(`<img src="${src}" alt="" draggable="false" style="transform: translate(${x.toFixed(1)}px, ${y.toFixed(1)}px);">`);
        }
      }

      this.tilesEl.innerHTML = fragments.join('');
      this.tileKeys = nextKeys;
    }

    renderOverlay() {
      const size = this.size;
      this.overlay.setAttribute('viewBox', `0 0 ${size.width} ${size.height}`);
      this.overlay.setAttribute('width', size.width);
      this.overlay.setAttribute('height', size.height);

      if (this.data.kind === 'route') {
        this.renderRouteOverlay(size);
        return;
      }
      this.renderLatestOverlay(size);
    }

    renderLatestOverlay(size) {
      const nodes = [];
      for (const point of this.data.points || []) {
        const pos = this.project(point);
        const color = point.color || '#2563eb';
        const labelX = Math.min(pos.x + 16, size.width - 150);
        const labelY = Math.max(pos.y - 12, 22);
        nodes.push(
          `<g><circle cx="${pos.x.toFixed(1)}" cy="${pos.y.toFixed(1)}" r="10" fill="${escapeText(color)}"></circle>` +
          `<circle cx="${pos.x.toFixed(1)}" cy="${pos.y.toFixed(1)}" r="18" fill="${escapeText(color)}" opacity=".16"></circle>` +
          `<text x="${labelX.toFixed(1)}" y="${labelY.toFixed(1)}">${escapeText(point.name || 'device')}</text>` +
          `<title>${escapeText(point.name || 'device')} ${escapeText(point.time || '')}</title></g>`
        );
      }
      this.overlay.innerHTML = nodes.join('');
    }

    renderRouteOverlay() {
      const points = this.data.points || [];
      const stops = this.data.stops || [];
      const route = points.map(point => {
        const pos = this.project(point);
        return `${pos.x.toFixed(1)},${pos.y.toFixed(1)}`;
      }).join(' ');
      const nodes = [];

      if (route) {
        nodes.push(`<polyline class="route-line" points="${route}"></polyline>`);
      }

      for (const stop of stops) {
        const pos = this.project(stop);
        nodes.push(
          `<g><circle cx="${pos.x.toFixed(1)}" cy="${pos.y.toFixed(1)}" r="22" fill="#dc2626" opacity=".16"></circle>` +
          `<circle cx="${pos.x.toFixed(1)}" cy="${pos.y.toFixed(1)}" r="6" fill="#dc2626"></circle>` +
          `<title>${escapeText(stop.duration_minutes || 0)} minutes</title></g>`
        );
      }

      if (points.length) {
        const start = this.project(points[0]);
        const end = this.project(points[points.length - 1]);
        nodes.push(`<circle cx="${start.x.toFixed(1)}" cy="${start.y.toFixed(1)}" r="8" fill="#16a34a"><title>Start</title></circle>`);
        nodes.push(`<circle cx="${end.x.toFixed(1)}" cy="${end.y.toFixed(1)}" r="8" fill="#dc2626"><title>End</title></circle>`);
      }

      this.overlay.innerHTML = nodes.join('');
    }

    render() {
      this.renderTiles();
      this.renderOverlay();
    }
  }

  document.querySelectorAll('.ot-map').forEach(el => new TileMap(el));
})();
</script>
"""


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
.ot-map {{ position: relative; height: var(--map-height, 430px); min-height: 300px; overflow: hidden; background: #eef2f7; cursor: grab; touch-action: none; user-select: none; }}
.ot-map.dragging {{ cursor: grabbing; }}
.map-tiles, .map-overlay {{ position: absolute; inset: 0; }}
.map-tiles img {{ position: absolute; width: 256px; height: 256px; max-width: none; user-select: none; pointer-events: none; }}
.map-overlay {{ width: 100%; height: 100%; pointer-events: none; }}
.map-overlay text {{ font-size: 15px; font-weight: 800; fill: #1f2937; paint-order: stroke; stroke: white; stroke-width: 4px; }}
.map-overlay .route-line {{ fill: none; stroke: #2563eb; stroke-width: 4; stroke-linecap: round; stroke-linejoin: round; }}
.map-controls {{ position: absolute; top: 10px; left: 10px; display: grid; gap: 6px; z-index: 3; }}
.map-controls button {{ width: 34px; height: 34px; padding: 0; border-radius: 8px; border: 1px solid rgba(15,23,42,.25); background: white; color: #111827; box-shadow: 0 2px 10px rgba(15,23,42,.16); font-size: 1.25rem; line-height: 1; }}
.map-credit {{ position: absolute; right: 8px; bottom: 6px; z-index: 3; padding: 2px 6px; border-radius: 6px; background: rgba(255,255,255,.86); font-size: .75rem; font-weight: 700; }}
.map-credit a {{ display: inline; margin: 0; padding: 0; border-radius: 0; background: transparent; color: #1f2937; font-size: inherit; font-weight: inherit; }}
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
{MAP_SCRIPT}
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


def make_server(
    settings: config.RuntimeSettings | None = None,
) -> ThreadingHTTPServer:
    if settings is None:
        config.ensure_runtime_dirs()
        viewer = config.ViewerSettings(
            host=config.VIEWER_HOST,
            port=config.VIEWER_PORT,
            tls=config.VIEWER_TLS,
            cert_file=config.VIEWER_CERT_FILE,
            key_file=config.VIEWER_KEY_FILE,
        )
    else:
        settings = config.ensure_runtime_dirs(settings)
        viewer = settings.viewer

    server = ThreadingHTTPServer((viewer.host, viewer.port), Handler)

    if viewer.tls:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(
            certfile=str(viewer.cert_file),
            keyfile=str(viewer.key_file),
        )
        server.socket = context.wrap_socket(server.socket, server_side=True)

    return server


def main(settings: config.RuntimeSettings | None = None) -> None:
    settings = settings or config.load_runtime_settings()
    viewer = settings.viewer
    scheme = "https" if viewer.tls else "http"
    print(f"OwnTracks viewer running on {scheme}://{viewer.host}:{viewer.port}/", flush=True)
    make_server(settings).serve_forever()


if __name__ == "__main__":
    main()
