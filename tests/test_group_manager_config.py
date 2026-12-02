"""Tests for the independent group manager settings."""

import os
import unittest
from unittest.mock import patch

from group_manager.config import Settings


class GroupManagerSettingsTests(unittest.TestCase):
    def test_requires_its_own_bot_token(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "BOT_TOKEN"):
                Settings.from_env()

    def test_reads_token_and_port(self):
        with patch.dict(os.environ, {"BOT_TOKEN": "test-token", "PORT": "9000"}, clear=True):
            settings = Settings.from_env()
        self.assertEqual(settings.bot_token, "test-token")
        self.assertEqual(settings.port, 9000)


if __name__ == "__main__":
    unittest.main()
