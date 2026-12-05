import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import bot2_app


class FakeBot:
    def __init__(self, members):
        self.members = members

    async def get_chat_member(self, chat_id, user_id):
        return self.members[user_id]


class TagMemberClassificationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = bot2_app.DB_PATH
        bot2_app.DB_PATH = Path(self.temp_dir.name) / "tags.sqlite3"
        bot2_app.init_db()
        self.chat_id = -100123
        now = datetime.now(timezone.utc)
        with bot2_app.db() as connection:
            connection.executemany(
                "INSERT INTO seen_members(chat_id,user_id,full_name) VALUES(?,?,?)",
                [
                    (self.chat_id, 101, "عضو فعال"),
                    (self.chat_id, 102, "عضو غیرفعال"),
                    (self.chat_id, 103, "عضو خارج‌شده"),
                ],
            )
            connection.execute(
                "INSERT INTO daily_user_activity(chat_id,user_id,activity_date,messages,last_seen) "
                "VALUES(?,?,?,?,?)",
                (self.chat_id, 101, now.date().isoformat(), 1, now.isoformat()),
            )
            old = (now - timedelta(days=2)).isoformat()
            connection.execute(
                "INSERT INTO daily_user_activity(chat_id,user_id,activity_date,messages,last_seen) "
                "VALUES(?,?,?,?,?)",
                (self.chat_id, 102, (now - timedelta(days=2)).date().isoformat(), 1, old),
            )
            connection.commit()
        self.bot = FakeBot({
            101: SimpleNamespace(status=bot2_app.ChatMemberStatus.MEMBER, is_member=True),
            102: SimpleNamespace(status=bot2_app.ChatMemberStatus.MEMBER, is_member=True),
            103: SimpleNamespace(status=bot2_app.ChatMemberStatus.LEFT, is_member=False),
        })

    def tearDown(self):
        bot2_app.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    async def test_active_and_inactive_are_separate_and_only_current_members_are_returned(self):
        active = await bot2_app._tag_category_members(self.chat_id, "users_active", self.bot)
        inactive = await bot2_app._tag_category_members(self.chat_id, "users_inactive", self.bot)

        self.assertEqual([row["user_id"] for row in active], [101])
        self.assertEqual([row["user_id"] for row in inactive], [102])
        self.assertFalse({row["user_id"] for row in active} & {row["user_id"] for row in inactive})
        self.assertNotIn(103, [row["user_id"] for row in active + inactive])

    async def test_inactive_threshold_is_one_day_and_small_groups_return_all_eligible_members(self):
        all_members = await bot2_app._tag_category_members(self.chat_id, "users_all", self.bot)
        inactive = await bot2_app._tag_category_members(self.chat_id, "users_inactive", self.bot)

        self.assertEqual({row["user_id"] for row in all_members}, {101, 102})
        self.assertEqual({row["user_id"] for row in inactive}, {102})


if __name__ == "__main__":
    unittest.main()
