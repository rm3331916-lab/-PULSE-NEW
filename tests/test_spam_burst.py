import unittest

import bot2_app
from pulse.spam_detection import media_signature


class RepeatedSpamBurstTests(unittest.TestCase):
    def test_two_matching_messages_are_not_yet_a_confirmed_burst(self):
        entries = [
            (1.0, "spam text", None, 101),
            (2.0, "spam text", None, 102),
        ]
        self.assertEqual(
            bot2_app.repeated_burst_message_ids(entries, text="spam text"),
            [],
        )

    def test_third_matching_text_returns_all_three_message_ids(self):
        entries = [
            (1.0, "spam text", None, 101),
            (2.0, "spam text", None, 102),
            (3.0, "spam text", None, 103),
            (4.0, "different text", None, 104),
        ]
        self.assertEqual(
            bot2_app.repeated_burst_message_ids(entries, text="spam text"),
            [101, 102, 103],
        )

    def test_third_matching_media_returns_all_three_message_ids(self):
        entries = [
            (1.0, "", "sticker:abc", 201),
            (2.0, "", "sticker:abc", 202),
            (3.0, "", "sticker:abc", 203),
            (4.0, "", "sticker:xyz", 204),
        ]
        self.assertEqual(
            bot2_app.repeated_burst_message_ids(entries, signature="sticker:abc"),
            [201, 202, 203],
        )

    def test_mixed_text_or_media_does_not_count_as_same_burst(self):
        entries = [
            (1.0, "spam text", None, 101),
            (2.0, "other text", None, 102),
            (3.0, "spam text", None, 103),
        ]
        self.assertEqual(
            bot2_app.repeated_burst_message_ids(entries, text="spam text"),
            [],
        )

    def test_animation_and_gif_document_have_repeat_signatures(self):
        animation = type("Media", (), {"file_unique_id": "animation-123"})()
        gif_document = type("Media", (), {"file_unique_id": "gif-456", "mime_type": "image/gif"})()
        self.assertEqual(
            media_signature(type("Message", (), {"animation": animation})()),
            "animation:animation-123",
        )
        self.assertEqual(
            media_signature(type("Message", (), {"document": gif_document})()),
            "document:gif-456",
        )

    def test_helper_requires_exactly_one_match_type(self):
        entries = [(1.0, "x", "file:x", 1)]
        self.assertEqual(bot2_app.repeated_burst_message_ids(entries), [])
        self.assertEqual(
            bot2_app.repeated_burst_message_ids(entries, text="x", signature="file:x"),
            [],
        )


if __name__ == "__main__":
    unittest.main()
