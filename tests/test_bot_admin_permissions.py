import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import bot2_app


class BotAdminPermissionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = bot2_app.DB_PATH
        bot2_app.DB_PATH = Path(self.temp_dir.name) / "permissions.sqlite3"
        bot2_app.init_db()

    def tearDown(self):
        bot2_app.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def test_bot_permissions_default_to_denied(self):
        permissions = bot2_app.bot_permissions_for(-100123, 456)
        self.assertTrue(all(value is False for value in permissions.values()))

    def test_bot_permissions_are_separate_from_telegram_admin_rights(self):
        with bot2_app.db() as connection:
            connection.execute(
                "INSERT INTO bot_managed_admins(chat_id,user_id,rights_json,added_by) "
                "VALUES(?,?,?,?)",
                (-100123, 456, '{"can_delete_messages": true}', 1),
            )
            connection.commit()

        permissions = bot2_app.bot_permissions_for(-100123, 456)
        self.assertFalse(any(permissions.values()))

        permissions["locks"] = True
        with bot2_app.db() as connection:
            connection.execute(
                "INSERT INTO bot_admin_permissions(chat_id,user_id,permissions_json,updated_by) "
                "VALUES(?,?,?,?)",
                (-100123, 456, bot2_app.json.dumps(permissions), 1),
            )
            connection.commit()

        saved = bot2_app.bot_permissions_for(-100123, 456)
        self.assertTrue(saved["locks"])
        self.assertFalse(saved["security"])
        with bot2_app.db() as connection:
            telegram_rights = connection.execute(
                "SELECT rights_json FROM bot_managed_admins WHERE chat_id=? AND user_id=?",
                (-100123, 456),
            ).fetchone()
        self.assertEqual(bot2_app.json.loads(telegram_rights["rights_json"]),
                         {"can_delete_messages": True})

    def test_admin_management_commands_are_not_regular_bot_sections(self):
        for text in ("مدیران", "دسترسی"):
            update = SimpleNamespace(
                effective_message=SimpleNamespace(text=text)
            )
            self.assertEqual(
                bot2_app.command_bot_feature(update),
                "admin_management",
            )

    def test_each_named_bot_section_has_an_independent_permission_key(self):
        keys = [key for key, _ in bot2_app.BOT_PERMISSION_SECTIONS]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertIn("locks", keys)
        self.assertIn("group_locks", keys)
        self.assertIn("advanced_settings", keys)
        self.assertIn("security", keys)
        self.assertIn("members", keys)
        self.assertIn("stats", keys)


if __name__ == "__main__":
    unittest.main()
