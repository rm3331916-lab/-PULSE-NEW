"""Regression tests ensuring ordinary media is not blanket-deleted."""
import unittest
from types import SimpleNamespace

from bot2_app import message_lock_matches, select_message_lock_action
from pulse.ai_moderation import contains_profanity_text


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
        msg = message(text="سلام", photo=[])
        matches = message_lock_matches(msg, msg.text)
        self.assertNotIn("photo", matches)
        self.assertNotIn("media", matches)

    def test_normal_media_payloads_never_match_broad_media_lock(self):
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
                matches = message_lock_matches(message(**{field: payload}), "")
                self.assertNotIn("media", matches)

    def test_gif_document_never_matches_generic_file_lock(self):
        msg = message(document=SimpleNamespace(mime_type="image/gif"))
        matches = message_lock_matches(msg, "")
        self.assertIn("gif", matches)
        self.assertNotIn("file", matches)
        self.assertNotIn("media", matches)
        selected, action = select_message_lock_action(matches, {"lock_file_action": 1})
        self.assertEqual((selected, action), (None, 0))

    def test_native_telegram_animation_has_no_deletion_lock(self):
        msg = message(animation=object())
        matches = message_lock_matches(msg, "")
        self.assertIn("gif", matches)
        self.assertNotIn("file", matches)
        selected, action = select_message_lock_action(matches, {"lock_file_action": 1})
        self.assertEqual((selected, action), (None, 0))

    def test_repeated_gifs_are_not_treated_as_media_spam(self):
        from pulse.spam_detection import media_signature
        animation = SimpleNamespace(file_unique_id="same-animation")
        gif_document = SimpleNamespace(file_unique_id="same-document", mime_type="image/gif")
        self.assertIsNone(media_signature(message(animation=animation)))
        self.assertIsNone(media_signature(message(document=gif_document)))

    def test_umbrella_media_setting_cannot_delete_ordinary_media(self):
        payloads = (
            message(photo=[object()]),
            message(animation=object()),
            message(sticker=object()),
        )
        settings = {"lock_media_action": 1}
        for msg in payloads:
            with self.subTest(msg=msg):
                matches = message_lock_matches(msg, "")
                self.assertEqual(select_message_lock_action(matches, settings), (None, 0))

    def test_explicit_photo_lock_still_works_when_enabled(self):
        matches = message_lock_matches(message(photo=[object()]), "")
        selected, action = select_message_lock_action(
            matches, {"lock_photo_action": 1}
        )
        self.assertEqual((selected, action), ("photo", 1))

    def test_specific_photo_lock_off_leaves_photo_untouched(self):
        matches = message_lock_matches(message(photo=[object()]), "")
        selected, action = select_message_lock_action(
            matches, {"lock_photo_action": 0, "lock_media_action": 1}
        )
        self.assertEqual((selected, action), (None, 0))

    def test_media_off_does_not_override_specific_video_lock(self):
        matches = message_lock_matches(message(video=object()), "")
        selected, action = select_message_lock_action(
            matches,
            {"lock_video_action": 1, "lock_media_action": 0},
        )
        self.assertEqual((selected, action), ("video", 1))

    def test_ocr_text_profanity_detection_is_word_bounded(self):
        self.assertTrue(contains_profanity_text("متن شامل fuck است"))
        self.assertTrue(contains_profanity_text("این کلمه کصکش نوشته شده"))
        self.assertFalse(contains_profanity_text("This is a normal sticker"))
        self.assertFalse(contains_profanity_text("classical"))

    def test_warning_action_does_not_require_restrict_permission(self):
        from bot2_app import lock_action_required_permission
        self.assertIsNone(lock_action_required_permission(3))

    def test_mute_and_ban_require_restrict_permission(self):
        from bot2_app import lock_action_required_permission
        self.assertEqual(lock_action_required_permission(2)[0], "can_restrict_members")
        self.assertEqual(lock_action_required_permission(4)[0], "can_restrict_members")


if __name__ == "__main__":
    unittest.main()
