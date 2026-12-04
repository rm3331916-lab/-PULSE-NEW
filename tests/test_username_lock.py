import unittest
from types import SimpleNamespace

from telegram import MessageEntity
from bot2_app import LOCK_ACTION_FIELDS, message_lock_matches, select_message_lock_action


def make_message(text="", entities=None, caption_entities=None, username=None):
    return SimpleNamespace(
        text=text, caption=None, entities=entities or [],
        caption_entities=caption_entities or [], forward_origin=None,
        invoice=None, successful_payment=None, location=None, venue=None,
        contact=None, photo=None, video=None, voice=None, audio=None,
        game=None, sticker=None, document=None, via_bot=None, video_note=None,
        from_user=SimpleNamespace(username=username),
    )


class UsernameLockTests(unittest.TestCase):
    def test_detects_plain_username_mention(self):
        msg = make_message("سلام به @sample_user")
        self.assertIn("username", message_lock_matches(msg, msg.text))

    def test_detects_telegram_profile_link(self):
        msg = make_message("پروفایل: https://t.me/sample_user")
        self.assertIn("username", message_lock_matches(msg, msg.text))

    def test_detects_telegram_mention_entity(self):
        entity = MessageEntity(type=MessageEntity.MENTION, offset=8, length=12)
        msg = make_message("سلام به @sample_user", entities=[entity])
        self.assertIn("username", message_lock_matches(msg, msg.text))

    def test_detects_clickable_text_mention_entity(self):
        entity = MessageEntity(type=MessageEntity.TEXT_MENTION, offset=0, length=8,
                               user=SimpleNamespace(id=123))
        msg = make_message("این کاربر", entities=[entity])
        self.assertIn("username", message_lock_matches(msg, msg.text))

    def test_sender_own_username_does_not_trigger_lock(self):
        msg = make_message("سلام، روز بخیر", username="sample_user")
        self.assertNotIn("username", message_lock_matches(msg, msg.text))

    def test_username_lock_action_has_priority_over_other_matching_locks(self):
        settings = {
            LOCK_ACTION_FIELDS["username"]: 1,
            LOCK_ACTION_FIELDS["persian"]: 4,
            LOCK_ACTION_FIELDS["text"]: 3,
        }
        msg = make_message("سلام به @sample_user")
        matches = message_lock_matches(msg, msg.text)
        matches = ["username"] + [key for key in matches if key != "username"]
        self.assertEqual(select_message_lock_action(matches, settings), ("username", 1))

    def test_username_lock_can_select_delete_action(self):
        settings = {LOCK_ACTION_FIELDS["username"]: 1}
        self.assertEqual(select_message_lock_action(["username"], settings), ("username", 1))


if __name__ == "__main__":
    unittest.main()
