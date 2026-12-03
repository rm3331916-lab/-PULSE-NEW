import tempfile
import unittest
from pathlib import Path

from pulse.group_management import init_management_db, group_controls, set_control


class GroupManagementTests(unittest.TestCase):
    def test_group_controls_persist(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "bot2.sqlite3")
            init_management_db(path)
            initial = group_controls(path, -100123)
            self.assertEqual(initial["betrayal_count"], 3)
            self.assertEqual(initial["betrayal_window"], 2)
            self.assertEqual(initial["betrayal_action"], "demote")
            set_control(path, -100123, "betrayal_count", 6)
            set_control(path, -100123, "betrayal_window", 5)
            set_control(path, -100123, "betrayal_action", "warn")
            updated = group_controls(path, -100123)
            self.assertEqual(updated["betrayal_count"], 6)
            self.assertEqual(updated["betrayal_window"], 5)
            self.assertEqual(updated["betrayal_action"], "warn")

    def test_unknown_control_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "bot2.sqlite3")
            init_management_db(path)
            set_control(path, -100123, "arbitrary_sql", 1)
            self.assertEqual(group_controls(path, -100123)["betrayal_enabled"], 0)


if __name__ == "__main__":
    unittest.main()
