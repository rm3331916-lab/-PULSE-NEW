from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bot2_app


class LockDefaultTests(unittest.TestCase):
    def test_new_groups_start_with_link_delete_and_legacy_flag_in_sync(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(bot2_app, "DB_PATH", Path(directory) / "locks.sqlite3"):
                bot2_app.init_db()
                bot2_app.ensure_group(-100321, "new group")
                saved = bot2_app.settings(-100321)
                self.assertEqual(saved["lock_link_action"], 1)
                self.assertEqual(saved["lock_links"], 1)
                self.assertEqual(saved["lock_forward_action"], 0)


if __name__ == "__main__":
    unittest.main()
