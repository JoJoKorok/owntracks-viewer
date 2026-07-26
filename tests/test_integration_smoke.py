"""Practical local smoke coverage across ingestion, persistence, and HTTP."""

from __future__ import annotations

import base64
import http.client
import json
import threading
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from owntracks_viewer import config, history_search, mqtt_logger, server
from tests.support import TemporaryDirectoryTestCase


class LocalIntegrationSmokeTests(TemporaryDirectoryTestCase):
    def test_mqtt_jsonl_latest_history_health_and_authentication(self) -> None:
        log_dir = self.temp_path / "logs"
        results_dir = self.temp_path / "history_results"
        event_time = datetime.now(timezone.utc).replace(microsecond=0)
        payload = {
            "_type": "location",
            "tst": int(event_time.timestamp()),
            "lat": 38.9,
            "lon": -77.0,
            "acc": 8,
            "batt": 80,
        }

        mqtt_logger.log_message(
            "owntracks/alice/phone",
            json.dumps(payload).encode("utf-8"),
            log_dir,
        )

        log_path = next(log_dir.glob("*.jsonl"))
        lines = log_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        record = json.loads(lines[0])
        self.assertEqual(
            set(record),
            {"received_at_utc", "topic", "payload"},
        )
        self.assertEqual(record["topic"], "owntracks/alice/phone")
        self.assertEqual(json.loads(record["payload"]), payload)

        with (
            patch.object(config, "LOG_DIR", log_dir),
            patch.object(config, "HISTORY_RESULTS_DIR", results_dir),
            patch.object(config, "FALLBACK_DATA_DIR", self.temp_path / "fallback"),
            patch.object(config, "LATEST_SCAN_FILES", 3),
            patch.object(config, "LATEST_MAX_LINES_PER_FILE", 1_000),
            patch.object(config, "HISTORY_MIN_KEEP_SECONDS", 0),
            patch.object(config, "HISTORY_MIN_KEEP_DISTANCE_M", 0.0),
        ):
            latest = server.load_latest()
            self.assertEqual(latest["alice/phone"]["latest"]["lat"], 38.9)

            start = (event_time - timedelta(minutes=1)).isoformat()
            end = (event_time + timedelta(minutes=1)).isoformat()
            result = history_search.run_search(
                "alice/phone",
                start,
                end,
                "integration-smoke",
            )
            self.assertEqual(result["raw_points_in_range"], 1)
            self.assertEqual(result["display_points"], 1)
            saved = json.loads(
                (results_dir / "integration-smoke.json").read_text(encoding="utf-8")
            )
            self.assertEqual(saved["points"], result["points"])

            httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                connection = http.client.HTTPConnection(
                    "127.0.0.1",
                    httpd.server_address[1],
                    timeout=5,
                )
                connection.request("GET", "/healthz")
                response = connection.getresponse()
                self.assertEqual((response.status, response.read()), (200, b"ok\n"))

                connection.request("GET", "/")
                response = connection.getresponse()
                self.assertEqual(response.status, 401)
                response.read()

                credentials = base64.b64encode(b"smoke:secret").decode("ascii")
                with patch.object(
                    server.auth,
                    "verify_basic_auth",
                    return_value=True,
                ):
                    connection.request(
                        "GET",
                        "/",
                        headers={"Authorization": f"Basic {credentials}"},
                    )
                    response = connection.getresponse()
                    body = response.read().decode("utf-8")
                self.assertEqual(response.status, 200)
                self.assertIn("alice/phone", body)
                connection.close()
            finally:
                httpd.shutdown()
                httpd.server_close()
                thread.join(timeout=5)

