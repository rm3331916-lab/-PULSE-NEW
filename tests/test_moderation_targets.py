import unittest

from bot2_app import mute_duration, normalize_user_id_digits, resolve_text_alias


class ModerationTargetAndMuteDurationTests(unittest.TestCase):
    def test_persian_and_arabic_digits_are_normalized(self):
        self.assertEqual(normalize_user_id_digits("۱۲۳٤٥"), "12345")

    def test_numeric_target_with_minutes(self):
        self.assertEqual(mute_duration(["123456", "15", "دقیقه"]), (15, "۱۵ دقیقه"))

    def test_username_target_with_hours(self):
        self.assertEqual(mute_duration(["@sample_user", "2", "ساعت"]), (120, "۲ ساعت"))

    def test_compact_hour_suffix(self):
        self.assertEqual(mute_duration(["123456", "3h"]), (180, "۳ ساعت"))

    def test_reply_target_with_persian_minute_digits(self):
        self.assertEqual(mute_duration(["۲۰", "دقیقه"], has_reply=True), (20, "۲۰ دقیقه"))

    def test_default_is_ten_minutes(self):
        self.assertEqual(mute_duration(["123456"]), (10, "۱۰ دقیقه"))

    def test_mute_alias_remains_simple(self):
        self.assertEqual(resolve_text_alias("سکوت"), ("mute", []))


if __name__ == "__main__":
    unittest.main()
