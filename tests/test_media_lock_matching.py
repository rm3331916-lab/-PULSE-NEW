"""Regression tests for independent and umbrella media moderation locks."""
import unittest
from types import SimpleNamespace

from bot2_app import message_lock_matches, select_message_lock_action


def message(**overrides):
    values = {
        "forward_origin": None,
        "entities": [],
        "caption_entities": [],
        "text": None,
        "caption": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class MediaLockMatchingTests(unittest.TestCase):
    def test_plain_text_does_not_match_media(self):
        msg = message(text="سلام، پیام معمولی")
        self.assertNotIn("media", message_lock_matches(msg, msg.text))

    def test_emoji_only_does_not_match_media(self):
        msg = message(text="😀🔥")
        matches = message_lock_matches(msg, msg.text)
        self.assertIn("emoji", matches)
        self.assertNotIn("media", matches)

    def test_empty_optional_media_collections_do_not_match_media(self):
        # An empty Telegram photo sequence is not an uploaded photo.
        msg = message(text="سلام", photo=[])
        self.assertNotIn("media", message_lock_matches(msg, msg.text))

    def test_enabled_media_lock_does_not_select_for_plain_text_or_empty_photo(self):
        settings = {"lock_media_action": 1}
        for msg in (message(text="سلام"), message(text="سلام", photo=[])):
            with self.subTest(msg=msg):
                matches = message_lock_matches(msg, msg.text)
                self.assertEqual(select_message_lock_action(matches, settings), (None, 0))

    def test_each_supported_media_payload_matches_umbrella_media(self):
        payloads = (
            ("photo", [object()]),
            ("video", object()),
            ("animation", object()),
            ("voice", object()),
            ("audio", object()),
            ("sticker", object()),
            ("document", SimpleNamespace(mime_type="application/pdf")),
            ("video_note", object()),
        )
        for field, payload in payloads:
            with self.subTest(field=field):
                msg = message(**{field: payload})
                self.assertIn("media", message_lock_matches(msg, ""))

    def test_gif_document_matches_gif_file_and_media(self):
        msg = message(document=SimpleNamespace(mime_type="image/gif"))
        matches = message_lock_matches(msg, "")
        self.assertIn("gif", matches)
        self.assertIn("file", matches)
        self.assertIn("media", matches)

    def test_specific_lock_action_has_priority_over_media_fallback(self):
        matches = message_lock_matches(message(photo=[object()]), "")
        selected, action = select_message_lock_action(
            matches,
            {"lock_photo_action": 3, "lock_media_action": 1},
        )
        self.assertEqual((selected, action), ("photo", 3))

    def test_media_fallback_applies_when_specific_lock_is_off(self):
        matches = message_lock_matches(message(photo=[object()]), "")
        selected, action = select_message_lock_action(
            matches,
            {"lock_photo_action": 0, "lock_media_action": 1},
        )
        self.assertEqual((selected, action), ("media", 1))

    def test_media_off_does_not_override_specific_lock(self):
        matches = message_lock_matches(message(video=object()), "")
        selected, action = select_message_lock_action(
            matches,
            {"lock_video_action": 1, "lock_media_action": 0},
        )
        self.assertEqual((selected, action), ("video", 1))

    def test_warning_action_does_not_require_restrict_permission(self):
        from bot2_app import lock_action_required_permission
        self.assertIsNone(lock_action_required_permission(3))

    def test_mute_and_ban_require_restrict_permission(self):
        from bot2_app import lock_action_required_permission
        self.assertEqual(lock_action_required_permission(2)[0], "can_restrict_members")
        self.assertEqual(lock_action_required_permission(4)[0], "can_restrict_members")


if __name__ == "__main__":
    unittest.main()
