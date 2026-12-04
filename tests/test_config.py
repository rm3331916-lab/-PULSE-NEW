import os
import unittest
from unittest.mock import patch

from pulse.config import Settings


class SettingsTests(unittest.TestCase):
    def test_requires_pulse_guard_token(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                Settings.from_env()

    def test_prefers_pulse_guard_token(self):
        with patch.dict(
            os.environ,
            {"PULSE_GUARD_TOKEN": "new:token", "BOT_TOKEN": "old:token"},
            clear=True,
        ):
            settings = Settings.from_env()
        self.assertEqual(settings.bot_token, "new:token")

    def test_accepts_bot_token_as_compatibility_fallback(self):
        with patch.dict(os.environ, {"BOT_TOKEN": "123:abc"}, clear=True):
            settings = Settings.from_env()
        self.assertEqual(settings.bot_token, "123:abc")

    def test_loads_optional_owner(self):
        with patch.dict(
            os.environ,
            {
                "PULSE_GUARD_TOKEN": "123:abc",
                "OWNER_ID": "42",
                "PORT": "9000",
            },
            clear=True,
        ):
            settings = Settings.from_env()
        self.assertEqual(settings.owner_id, 42)
        self.assertEqual(settings.port, 9000)


if __name__ == "__main__":
    unittest.main()
