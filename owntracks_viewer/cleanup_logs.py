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


def main(settings: config.RuntimeSettings | None = None) -> None:
    settings = settings or config.legacy_runtime_settings()
    settings = config.ensure_runtime_dirs(settings)
    now = time.time()

    for path in settings.paths.log_dir.glob("*.jsonl"):
        age_days = (now - path.stat().st_mtime) / 86400
        if age_days >= settings.retention.compress_after_days:
            compress_file(path)

    for path in settings.paths.log_dir.glob("*.jsonl.gz"):
        age_days = (now - path.stat().st_mtime) / 86400
        if age_days >= settings.retention.delete_after_days:
            path.unlink()
            print(f"Deleted old compressed log {path.name}")


if __name__ == "__main__":
    main()
