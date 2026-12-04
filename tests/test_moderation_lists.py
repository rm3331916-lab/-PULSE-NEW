import tempfile
import unittest
from pathlib import Path

import bot2_app


class ModerationListTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = bot2_app.DB_PATH
        bot2_app.DB_PATH = Path(self.temp_dir.name) / "lists.sqlite3"
        bot2_app.init_db()

    def tearDown(self):
        bot2_app.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def test_lists_menu_contains_only_four_requested_working_lists(self):
        keys = [key for _, key in bot2_app.LIST_PAGE_1]
        self.assertEqual(keys, ["banned", "muted", "warnings", "tabchi"])
        markup = bot2_app.list_page_keyboard()
        callbacks = [button.callback_data for row in markup.inline_keyboard for button in row]
        self.assertEqual(callbacks.count("panel:lists_2"), 0)
        self.assertEqual(callbacks.count("panel:home"), 1)
        self.assertEqual(
            [x for x in callbacks if x.startswith("list:")],
            ["list:banned", "list:muted", "list:warnings", "list:tabchi"],
        )

    def test_tabchi_signal_is_separate_from_ban_mute_and_warning_records(self):
        with bot2_app.db() as connection:
            connection.execute(
                "INSERT INTO tabchi_signals(chat_id,user_id,username,full_name,reason) "
                "VALUES(?,?,?,?,?)",
                (-1001, 2002, "sample", "Sample User", "الگوی پیام تبلیغاتی/اسپم"),
            )
            connection.commit()
            tabchi = connection.execute(
                "SELECT user_id,reason FROM tabchi_signals WHERE chat_id=?", (-1001,)
            ).fetchall()
            bans = connection.execute(
                "SELECT user_id FROM moderation_records WHERE chat_id=? AND kind='ban'", (-1001,)
            ).fetchall()
            mutes = connection.execute(
                "SELECT user_id FROM moderation_records WHERE chat_id=? AND kind='mute'", (-1001,)
            ).fetchall()
        self.assertEqual(len(tabchi), 1)
        self.assertEqual(len(bans), 0)
        self.assertEqual(len(mutes), 0)


if __name__ == "__main__":
    unittest.main()
