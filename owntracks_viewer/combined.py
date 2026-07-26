"""Run the MQTT logger and web viewer in one process.

This is useful on platforms such as Render where one web service needs to own
the persistent disk that stores log data. Oracle deployments should normally
use the separate systemd services instead.
"""

from __future__ import annotations

import threading

from . import config, mqtt_logger, server


def main() -> None:
    settings = config.load_runtime_settings()
    logger_thread = threading.Thread(
        target=mqtt_logger.main,
        args=(settings,),
        name="mqtt-logger",
        daemon=True,
    )
    logger_thread.start()
    server.main(settings)


if __name__ == "__main__":
    main()
