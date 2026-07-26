"""Shared helpers for tests that need isolated runtime configuration."""

from __future__ import annotations

import os
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


@contextmanager
def isolated_environment(**values: str | None):
    """Temporarily replace OwnTracks-related environment variables."""
    clean_environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("OT_") and key != "PORT"
    }
    clean_environment.update(
        {key: value for key, value in values.items() if value is not None}
    )
    with patch.dict(os.environ, clean_environment, clear=True):
        yield


class TemporaryDirectoryTestCase(unittest.TestCase):
    """Test case that supplies a pathlib-backed temporary directory."""

    def setUp(self) -> None:
        self._temporary_directory = TemporaryDirectory()
        self.addCleanup(self._temporary_directory.cleanup)
        self.temp_path = Path(self._temporary_directory.name)
