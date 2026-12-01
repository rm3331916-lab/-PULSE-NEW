import os
import unittest
from unittest.mock import patch

from pulse.config import Settings


class SettingsTests(unittest.TestCase):
    def test_requires_bot_token(self):
        with patch.dict(os.environ, {"BOT_TOKEN": ""}, clear=True):
            with self.assertRaises(RuntimeError):
                Settings.from_env()

    def test_loads_optional_owner(self):
        with patch.dict(os.environ, {"BOT_TOKEN": "123:abc", "OWNER_ID": "42", "PORT": "9000"}, clear=True):
            settings = Settings.from_env()
        self.assertEqual(settings.owner_id, 42)
        self.assertEqual(settings.port, 9000)


if __name__ == "__main__":
    unittest.main()
