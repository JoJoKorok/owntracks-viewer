"""Tests for the characterization-suite helpers themselves."""

from __future__ import annotations

import os

from tests.support import TemporaryDirectoryTestCase, isolated_environment


class IsolatedEnvironmentTests(TemporaryDirectoryTestCase):
    def test_replaces_owntracks_variables_and_supplies_temp_path(self) -> None:
        os.environ["OT_EXISTING_TEST_VALUE"] = "outside"
        self.addCleanup(os.environ.pop, "OT_EXISTING_TEST_VALUE", None)

        with isolated_environment(OT_TEST_VALUE="inside"):
            self.assertNotIn("OT_EXISTING_TEST_VALUE", os.environ)
            self.assertEqual(os.environ["OT_TEST_VALUE"], "inside")
            self.assertTrue(self.temp_path.is_dir())

        self.assertEqual(os.environ["OT_EXISTING_TEST_VALUE"], "outside")
