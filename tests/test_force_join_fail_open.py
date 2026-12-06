"""Regression tests for force-join checks when Telegram membership lookup fails."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telegram.constants import ChatMemberStatus
from telegram.error import TelegramError

from bot2_app import enforce_force_join


def make_message():
    return SimpleNamespace(
        text="سلام",
        caption=None,
        forward_origin=None,
        entities=[],
        caption_entities=[],
        delete=AsyncMock(),
    )


class ForceJoinFailOpenTests(unittest.IsolatedAsyncioTestCase):
    async def test_membership_lookup_error_does_not_delete_any_message(self):
        message = make_message()
        bot = SimpleNamespace(
            get_chat_member=AsyncMock(side_effect=TelegramError("Forbidden")),
            send_message=AsyncMock(),
        )
        context = SimpleNamespace(bot=bot)
        chat = SimpleNamespace(id=-100123, title="test")
        user = SimpleNamespace(id=12345)

        configured = {
            "chat": {
                "enabled": 1,
                "channel_id": -100456,
                "channel_ref": "https://t.me/example",
            }
        }
        with patch("bot2_app.force_join_rows", return_value=configured):
            blocked = await enforce_force_join(message, chat, user, context)

        self.assertFalse(blocked)
        message.delete.assert_not_awaited()
        bot.send_message.assert_not_awaited()

    async def test_confirmed_non_member_is_still_blocked(self):
        message = make_message()
        bot = SimpleNamespace(
            get_chat_member=AsyncMock(
                return_value=SimpleNamespace(status=ChatMemberStatus.LEFT)
            ),
            send_message=AsyncMock(),
        )
        context = SimpleNamespace(bot=bot)
        chat = SimpleNamespace(id=-100123, title="test")
        user = SimpleNamespace(id=12345)

        configured = {
            "chat": {
                "enabled": 1,
                "channel_id": -100456,
                "channel_ref": "https://t.me/example",
            }
        }
        with patch("bot2_app.force_join_rows", return_value=configured):
            blocked = await enforce_force_join(message, chat, user, context)

        self.assertTrue(blocked)
        message.delete.assert_awaited_once()
        bot.send_message.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
