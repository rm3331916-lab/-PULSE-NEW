import tempfile
import unittest
from pathlib import Path

from pulse.storage import Storage


class StorageTests(unittest.TestCase):
    def test_settings_persist(self):
        with tempfile.TemporaryDirectory() as directory:
            storage = Storage(str(Path(directory) / "state.sqlite3"))
            self.assertIsNone(storage.get_setting(-1001, "welcome"))
            storage.set_setting(-1001, "welcome", "hello")
            self.assertEqual(storage.get_setting(-1001, "welcome"), "hello")


if __name__ == "__main__":
    unittest.main()
