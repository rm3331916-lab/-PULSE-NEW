import tempfile
import unittest
import sqlite3
from pathlib import Path

from pulse.group_management import (
    init_management_db, group_controls, set_control, parse_mute_duration,
    contains_profanity, register_panel_session, get_panel_session, touch_panel_session,
    install_group, is_group_installed,
)


class GroupManagementTests(unittest.TestCase):
    def test_group_controls_persist(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "bot2.sqlite3")
            init_management_db(path)
            initial = group_controls(path, -100123)
            self.assertEqual(initial["betrayal_count"], 3)
            self.assertEqual(initial["betrayal_window"], 2)
            self.assertEqual(initial["betrayal_action"], "demote")
            set_control(path, -100123, "betrayal_count", 6)
            set_control(path, -100123, "betrayal_window", 5)
            set_control(path, -100123, "betrayal_action", "warn")
            updated = group_controls(path, -100123)
            self.assertEqual(updated["betrayal_count"], 6)
            self.assertEqual(updated["betrayal_window"], 5)
            self.assertEqual(updated["betrayal_action"], "warn")

    def test_mute_duration_accepts_persian_numbers_and_hours(self):
        self.assertEqual(parse_mute_duration(["سکوت", "دو", "دقیقه"]), 2)
        self.assertEqual(parse_mute_duration(["سکوت", "۲", "دقیقه"]), 2)
        self.assertEqual(parse_mute_duration(["سکوت", "دو", "ساعت"]), 120)
        self.assertEqual(parse_mute_duration(["سکوت", "چهارصد", "دقیقه"]), 400)
        self.assertEqual(parse_mute_duration(["سکوت", "هفت", "ساعت"]), 420)

    def test_direct_bot_calls_are_recognized_without_matching_normal_sentences(self):
        from pulse.group_management import is_bot_call
        for phrase in ("ربات", "ربات؟", "هی ربات", "سلام ربات", "ربات جان", "  ربات   جان  "):
            self.assertTrue(is_bot_call(phrase), phrase)
        for phrase in ("ربات امروز خیلی خوب بود", "چرا اینقدر ربات ربات میکنی", "سلام"):
            self.assertFalse(is_bot_call(phrase), phrase)

    def test_new_groups_default_to_delete_and_warn_for_profanity(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "bot2.sqlite3")
            init_management_db(path)
            controls = group_controls(path, -100987)
            self.assertEqual(controls["profanity_mode"], "warn")

    def test_profanity_detection_matches_whole_words_only(self):
        self.assertTrue(contains_profanity("این یک واژه بی‌شرف است"))
        self.assertTrue(contains_profanity("این متن حرومزاده است"))
        self.assertFalse(contains_profanity("گوهری زیبا"))
        self.assertFalse(contains_profanity("گفتگو درباره گروه"))

    def test_panel_session_is_owned_and_refreshable(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "bot2.sqlite3")
            init_management_db(path)
            first = register_panel_session(path, -100123, 77, 42)
            session = get_panel_session(path, -100123, 77)
            self.assertEqual(session["owner_id"], 42)
            refreshed = touch_panel_session(path, -100123, 77, 42)
            self.assertNotEqual(first, refreshed)
            self.assertEqual(get_panel_session(path, -100123, 77)["expires_at"], refreshed)

    def test_group_install_is_owner_recorded(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "bot2.sqlite3")
            init_management_db(path)
            self.assertFalse(is_group_installed(path, -100321))
            install_group(path, -100321, "گروه آزمایشی", 42)
            self.assertTrue(is_group_installed(path, -100321))
            with sqlite3.connect(path) as db:
                subscription = db.execute(
                    "SELECT plan, expires_at FROM subscriptions WHERE chat_id=?",
                    (-100321,),
                ).fetchone()
            self.assertEqual(subscription[0], "trial")
            self.assertTrue(subscription[1])

    def test_unknown_control_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "bot2.sqlite3")
            init_management_db(path)
            set_control(path, -100123, "arbitrary_sql", 1)
            self.assertEqual(group_controls(path, -100123)["betrayal_enabled"], 0)


if __name__ == "__main__":
    unittest.main()
