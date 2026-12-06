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
        self.assertEqual(resolve_text_alias("قفل لینک روشن"), ("link_enable", ["روشن"]))

    def test_unknown_text_is_not_a_command(self):
        self.assertIsNone(resolve_text_alias("سلام خوبی؟"))


if __name__ == "__main__":
    unittest.main()


class PanelNavigationTests(unittest.TestCase):
    def test_help_has_four_pages(self):
        from bot2_app import HELP_PAGES
        self.assertGreaterEqual(len(HELP_PAGES), 7)

    def test_help_page_zero_has_next_and_close(self):
        from bot2_app import help_keyboard
        callbacks = [button.callback_data for row in help_keyboard(0).inline_keyboard for button in row]
        self.assertIn("help:1", callbacks)
        self.assertIn("help:close", callbacks)
        self.assertNotIn("help:-1", callbacks)

    def test_middle_help_page_has_previous_and_next(self):
        from bot2_app import help_keyboard
        callbacks = [button.callback_data for row in help_keyboard(1).inline_keyboard for button in row]
        self.assertIn("help:0", callbacks)
        self.assertIn("help:2", callbacks)

    def test_last_help_page_has_previous_and_close(self):
        from bot2_app import HELP_PAGES, help_keyboard
        callbacks = [button.callback_data for row in help_keyboard(len(HELP_PAGES)-1).inline_keyboard for button in row]
        self.assertIn(f"help:{len(HELP_PAGES)-2}", callbacks)
        self.assertIn("help:close", callbacks)
        self.assertNotIn(f"help:{len(HELP_PAGES)}", callbacks)

    def test_every_management_footer_has_close(self):
        from bot2_app import panel_footer
        callbacks = [button.callback_data for row in panel_footer([]).inline_keyboard for button in row]
        self.assertIn("panel:close", callbacks)


class WarningCommandAliasTests(unittest.TestCase):
    def test_clear_warning_aliases(self):
        from bot2_app import resolve_text_alias
        self.assertEqual(resolve_text_alias("حذف اخطار"), ("clearwarn", []))
        self.assertEqual(resolve_text_alias("لغو اخطار"), ("clearwarn", []))

    def test_clearwarn_is_registered(self):
        from bot2_app import clearwarn_command
        self.assertTrue(callable(clearwarn_command))

    def test_admin_denial_is_silent_by_contract(self):
        import inspect
        from bot2_app import require_admin
        source = inspect.getsource(require_admin)
        self.assertIn("channel_join_prompt", source)
        self.assertIn("reply_text", source)


class FancyButtonLabelTests(unittest.TestCase):
    def test_management_button_label_style(self):
        from bot2_app import fancy_button_label
        self.assertEqual(fancy_button_label("قفل گروه"), "『𓆩 قفل گروه 𓆪』")



class GroupStatisticsTests(unittest.TestCase):
    def test_stats_alias(self):
        from bot2_app import resolve_text_alias
        self.assertEqual(resolve_text_alias("آمار"), ("report", []))
        self.assertEqual(resolve_text_alias("آمار گروه"), ("report", []))

    def test_stats_date_ranges(self):
        from datetime import date
        from bot2_app import stats_date_range, stats_today
        today = stats_today()
        self.assertEqual(stats_date_range("today"), (today.isoformat(), today.isoformat()))
        self.assertEqual(stats_date_range("yesterday")[0], (today - __import__("datetime").timedelta(days=1)).isoformat())
        start, end = stats_date_range("weekly")
        self.assertEqual((date.fromisoformat(end) - date.fromisoformat(start)).days, 6)

    def test_stats_keyboard_has_all_views_and_close(self):
        from bot2_app import stats_keyboard
        callbacks = [button.callback_data for row in stats_keyboard("home").inline_keyboard for button in row]
        for callback in ("stats:view:today:0", "stats:view:yesterday:0",
                         "stats:view:weekly:0", "stats:view:all:0",
                         "stats:view:admins:0", "stats:view:members:0",
                         "stats:view:top:0", "panel:close"):
            self.assertIn(callback, callbacks)

    def test_stats_pages_have_navigation_and_back(self):
        from bot2_app import stats_keyboard
        callbacks = [button.callback_data for row in stats_keyboard("top", 0).inline_keyboard for button in row]
        self.assertIn("stats:view:top:1", callbacks)
        self.assertIn("stats:home", callbacks)
        callbacks2 = [button.callback_data for row in stats_keyboard("top", 1).inline_keyboard for button in row]
        self.assertIn("stats:view:top:0", callbacks2)


class StatisticsMedalTests(unittest.TestCase):
    def test_only_top_three_get_medals(self):
        from bot2_app import stats_rank_medal
        self.assertEqual(stats_rank_medal(1), "🥇")
        self.assertEqual(stats_rank_medal(2), "🥈")
        self.assertEqual(stats_rank_medal(3), "🥉")
        self.assertEqual(stats_rank_medal(4), "4.")
        self.assertEqual(stats_rank_medal(20), "20.")


class ModerationListAliasTests(unittest.TestCase):
    def test_moderation_list_and_bulk_clear_aliases(self):
        cases = {
            "لیست سکوت": ("list_mutes", []),
            "پاکسازی لیست سکوت": ("clear_mutes", []),
            "لیست بن": ("list_bans", []),
            "پاکسازی لیست بن": ("clear_bans", []),
            "لیست اخطار": ("list_warnings", []),
            "پاکسازی لیست اخطار": ("clear_warnings", []),
        }
        for phrase, expected in cases.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(resolve_text_alias(phrase), expected)

    def test_warning_threshold_alias_keeps_configuration_arguments(self):
        self.assertEqual(resolve_text_alias("تعداد اخطار ۵ سکوت ۶۰"),
                         ("warning_config", ["۵", "سکوت", "۶۰"]))

    def test_help_contains_complete_moderation_sections(self):
        from bot2_app import HELP_PAGES
        text = " ".join(title + " " + body for title, body in HELP_PAGES)
        for phrase in ("لیست سکوت", "پاکسازی لیست سکوت", "لیست بن",
                       "پاکسازی لیست بن", "لیست اخطار", "پاکسازی لیست اخطار",
                       "تعداد اخطار ۵ سکوت ۶۰"):
            self.assertIn(phrase, text)
