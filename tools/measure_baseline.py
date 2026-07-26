"""Capture a small, dependency-free runtime baseline.

Run this script on each deployment target before and after architectural
changes. The measurements intentionally cover interpreter startup and module
imports without starting network listeners or contacting an MQTT broker.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


MODULES = (
    "owntracks_viewer.config",
    "owntracks_viewer.auth",
    "owntracks_viewer.mqtt_logger",
    "owntracks_viewer.history_search",
    "owntracks_viewer.server",
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))


def resident_set_bytes() -> int | None:
    """Return this process's resident set size on Linux and Windows."""
    if sys.platform.startswith("linux"):
        status = Path("/proc/self/status")
        if not status.exists():
            return None
        for line in status.read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
        return None

    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        get_process_memory_info = ctypes.windll.psapi.GetProcessMemoryInfo
        get_process_memory_info.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        get_process_memory_info.restype = wintypes.BOOL
        process = ctypes.windll.kernel32.GetCurrentProcess()
        if get_process_memory_info(process, ctypes.byref(counters), counters.cb):
            return int(counters.WorkingSetSize)

    return None


def measure_imports() -> dict[str, int | float | None]:
    rss_before = resident_set_bytes()
    started = time.perf_counter()
    for module in MODULES:
        importlib.import_module(module)
    elapsed = time.perf_counter() - started
    rss_after = resident_set_bytes()

    return {
        "seconds": round(elapsed, 6),
        "rss_before_bytes": rss_before,
        "rss_after_bytes": rss_after,
        "rss_change_bytes": (
            rss_after - rss_before
            if rss_before is not None and rss_after is not None
            else None
        ),
    }


def measure_tests() -> dict[str, int | float]:
    started = time.perf_counter()
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "unittest",
            "discover",
            "-s",
            "tests",
        ],
        cwd=REPOSITORY_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return {
        "seconds": round(time.perf_counter() - started, 6),
        "exit_code": completed.returncode,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--skip-tests",
        action="store_true",
        help="Measure imports without running the characterization suite.",
    )
    args = parser.parse_args()

    result = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "platform": platform.platform(),
        "python": sys.version,
        "logical_cpu_count": os.cpu_count(),
        "imports": measure_imports(),
    }
    if not args.skip_tests:
        result["tests"] = measure_tests()

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
