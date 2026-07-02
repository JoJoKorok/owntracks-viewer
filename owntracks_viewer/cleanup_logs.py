"""Compress and expire OwnTracks log files."""

from __future__ import annotations

import gzip
import time

from . import config


def compress_file(path) -> None:
    gz_path = path.with_suffix(path.suffix + ".gz")
    if not gz_path.exists():
        with path.open("rb") as source:
            with gzip.open(gz_path, "wb") as target:
                target.writelines(source)
    path.unlink()
    print(f"Compressed {path.name} -> {gz_path.name}")


def main() -> None:
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    now = time.time()

    for path in config.LOG_DIR.glob("*.jsonl"):
        age_days = (now - path.stat().st_mtime) / 86400
        if age_days >= config.COMPRESS_AFTER_DAYS:
            compress_file(path)

    for path in config.LOG_DIR.glob("*.jsonl.gz"):
        age_days = (now - path.stat().st_mtime) / 86400
        if age_days >= config.DELETE_AFTER_DAYS:
            path.unlink()
            print(f"Deleted old compressed log {path.name}")


if __name__ == "__main__":
    main()
