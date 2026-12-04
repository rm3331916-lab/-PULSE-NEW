import asyncio
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from telegram.constants import ChatType
from pulse import user_intelligence as ui


class UserIntelligenceTests(unittest.TestCase):
    def test_all_new_user_intelligence_commands_are_persian_aliases(self):
        from bot2_app import resolve_text_alias
        self.assertEqual(resolve_text_alias("شناسایی عضو"), ("member_report", []))
        self.assertEqual(resolve_text_alias("پرونده عضو"), ("member_report", []))
        self.assertEqual(resolve_text_alias("بررسی عضو 42"), ("suspicious_member_check", ["42"]))
        self.assertEqual(resolve_text_alias("آمار اعضا"), ("member_statistics", []))
        self.assertEqual(resolve_text_alias("اعضای فعال"), ("active_members", []))
        self.assertEqual(resolve_text_alias("تحلیل پیام"), ("member_topics", []))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "test.sqlite3"
        self.patch_db = patch.object(ui, "DB_PATH", self.db_path)
        self.patch_db.start()
        ui.init_user_intelligence_db()
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "CREATE TABLE group_installations(chat_id INTEGER PRIMARY KEY, expires_at TEXT)"
            )
            conn.execute(
                "INSERT INTO group_installations(chat_id,expires_at) VALUES(?,?)",
                (-100123, (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()),
            )

    def tearDown(self):
        self.patch_db.stop()
        self.temp.cleanup()

    def _update(self, text):
        user = SimpleNamespace(id=42, username="member42", full_name="Member 42", is_bot=False)
        chat = SimpleNamespace(id=-100123, type=ChatType.SUPERGROUP)
        message = SimpleNamespace(
            text=text, caption=None, new_chat_members=None, left_chat_member=None,
            photo=None, video=None, document=None, voice=None, audio=None, sticker=None,
        )
        return SimpleNamespace(effective_message=message, effective_chat=chat, effective_user=user)

    def test_records_aggregate_counts_without_raw_text(self):
        asyncio.run(ui.observe_message(self._update("سلام https://example.com"), None))
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT message_count,link_count,persian_chars,latin_chars,last_text_hash "
                "FROM ui_member_stats WHERE chat_id=? AND user_id=?",
                (-100123, 42),
            ).fetchone()
        self.assertEqual(row[0], 1)
        self.assertEqual(row[1], 1)
        self.assertGreater(row[2], 0)
        self.assertGreater(row[3], 0)
        self.assertEqual(len(row[4]), 64)

    def test_detects_consecutive_duplicate_text(self):
        update = self._update("پیام تکراری")
        asyncio.run(ui.observe_message(update, None))
        asyncio.run(ui.observe_message(update, None))
        with sqlite3.connect(self.db_path) as conn:
            repeated = conn.execute(
                "SELECT repeat_count FROM ui_member_stats WHERE chat_id=? AND user_id=?",
                (-100123, 42),
            ).fetchone()[0]
        self.assertEqual(repeated, 1)

    def test_does_not_collect_from_uninstalled_group(self):
        update = self._update("سلام")
        update.effective_chat.id = -100999
        asyncio.run(ui.observe_message(update, None))
        with sqlite3.connect(self.db_path) as conn:
            count = conn.execute("SELECT COUNT(*) FROM ui_member_stats").fetchone()[0]
        self.assertEqual(count, 0)


if __name__ == "__main__":
    unittest.main()
