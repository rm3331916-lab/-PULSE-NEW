import unittest

from bot2_app import (
    MAIN_PANEL_ITEMS, LIST_PAGE_1, LIST_PAGE_2, SETTINGS_ITEMS, main_keyboard,
    list_page_keyboard, settings_keyboard, settings_submenu_keyboard,
)


def labels(markup):
    return [button.text for row in markup.inline_keyboard for button in row]


def callbacks(markup):
    return [button.callback_data for row in markup.inline_keyboard for button in row]


class PanelNavigationTests(unittest.TestCase):
    def test_main_menu_uses_current_persian_sections_without_reference_bot(self):
        self.assertEqual(
            [label for label, _ in MAIN_PANEL_ITEMS],
            ["لیست ها", "پنل لینک", "تنظیمات", "راهنما", "پشتیبانی", "تایید و بستن"],
        )
        self.assertEqual(len(labels(main_keyboard())), 6)
        self.assertNotIn("DIGIANTI", " ".join(labels(main_keyboard())))
        self.assertEqual(callbacks(main_keyboard())[-1], "panel:close")

    def test_lists_menu_contains_only_real_moderation_lists(self):
        self.assertEqual(
            LIST_PAGE_1,
            [
                ("لیست بن", "banned"),
                ("لیست سکوت", "muted"),
                ("لیست اخطار", "warnings"),
                ("لیست تبچی", "tabchi"),
            ],
        )
        markup = list_page_keyboard(1)
        self.assertEqual(
            [x for x in callbacks(markup) if x.startswith("list:")],
            ["list:banned", "list:muted", "list:warnings", "list:tabchi"],
        )
        self.assertEqual(LIST_PAGE_2, [])

    def test_settings_menu_and_navigation_match_current_panel(self):
        self.assertEqual(
            [label for label, _ in SETTINGS_ITEMS],
            ["قفل ها", "قفل هوشمند", "تنظیمات پیشرفته", "تایید و برگشت"],
        )
        self.assertEqual(
            callbacks(settings_keyboard()),
            ["panel:locks", "panel:group_locks", "panel:advanced_settings", "panel:home"],
        )
        self.assertEqual(
            callbacks(settings_submenu_keyboard()),
            ["panel:force_join_settings", "panel:advanced_settings_last", "panel:settings"],
        )


if __name__ == "__main__":
    unittest.main()
