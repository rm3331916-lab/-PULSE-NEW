import unittest

from bot2_app import resolve_text_alias


class PersianTextAliasTests(unittest.TestCase):
    def test_panel_alias_without_slash(self):
        self.assertEqual(resolve_text_alias("پنل"), ("panel", []))

    def test_help_alias(self):
        self.assertEqual(resolve_text_alias("راهنما"), ("help", []))

    def test_multiword_alias(self):
        self.assertEqual(resolve_text_alias("رفع سکوت"), ("unmute", []))

    def test_alias_arguments_are_preserved(self):
        self.assertEqual(resolve_text_alias("فیلتر کلمه | پاسخ"), ("filter", ["کلمه", "|", "پاسخ"]))

    def test_persian_lock_target_is_preserved(self):
        self.assertEqual(resolve_text_alias("قفل لینک روشن"), ("lock", ["لینک", "روشن"]))

    def test_unknown_text_is_not_a_command(self):
        self.assertIsNone(resolve_text_alias("سلام خوبی؟"))


if __name__ == "__main__":
    unittest.main()
