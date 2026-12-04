import unittest
from types import SimpleNamespace

from bot2_app import (
    MAIN_PANEL_ITEMS, LIST_PAGE_1, LIST_PAGE_2, SETTINGS_ITEMS, main_keyboard,
    list_page_keyboard, settings_keyboard, settings_submenu_keyboard, admin_permission_line,
)


def labels(markup):
    return [button.text for row in markup.inline_keyboard for button in row]


def callbacks(markup):
    return [button.callback_data for row in markup.inline_keyboard for button in row]


class PanelNavigationTests(unittest.TestCase):
    def test_main_menu_exact_order(self):
        self.assertEqual(
            [label for label, _ in MAIN_PANEL_ITEMS],
            ["لیست ها", "DIGIANTI", "تنظیمات", "راهنما", "پشتیبانی", "تایید و بستن"],
        )
        self.assertEqual(len(labels(main_keyboard())), 6)
        self.assertNotIn("panel:speaker_fun", callbacks(main_keyboard()))
        self.assertEqual(callbacks(main_keyboard())[-1], "panel:close")

    def test_list_page_one_items_and_pagination(self):
        markup = list_page_keyboard(1)
        shown = labels(markup)
        for label, _ in LIST_PAGE_1:
            self.assertTrue(any(label in item for item in shown), label)
        self.assertTrue(any("صفحه قبل" in item for item in shown))
        self.assertTrue(any("صفحه بعد" in item for item in shown))
        self.assertIn("panel:lists_2", callbacks(markup))

    def test_list_page_two_items_and_pagination(self):
        markup = list_page_keyboard(2)
        shown = labels(markup)
        for label, _ in LIST_PAGE_2:
            self.assertTrue(any(label in item for item in shown), label)
        self.assertTrue(any("صفحه قبل" in item for item in shown))
        self.assertTrue(any("تایید و برگشت" in item for item in shown))
        self.assertIn("panel:lists_1", callbacks(markup))

    def test_settings_menu_exact_order_and_navigation(self):
        self.assertEqual(
            [label for label, _ in SETTINGS_ITEMS],
            ["قفل ها", "قفل های گروه", "تنظیمات پیشرفته", "تایید و برگشت"],
        )
        self.assertEqual(
            callbacks(settings_keyboard()),
            ["panel:locks", "panel:group_locks", "panel:advanced_settings", "panel:home"],
        )
        self.assertEqual(len(labels(settings_keyboard())), 4)

    def test_settings_submenus_return_to_settings_in_same_panel_flow(self):
        self.assertEqual(callbacks(settings_submenu_keyboard()), ["panel:settings"])
        self.assertTrue(any("تایید و برگشت" in x for x in labels(settings_submenu_keyboard())))

    def test_admin_permissions_use_only_star_indicators(self):
        member = SimpleNamespace(
            user=SimpleNamespace(id=123, full_name="Admin"),
            can_delete_messages=True,
            can_restrict_members=False,
            can_invite_users=True,
            can_pin_messages=False,
            can_manage_chat=True,
            can_change_info=False,
        )
        result = admin_permission_line(member)
        self.assertIn("حذف پیام: ★", result)
        self.assertIn("محدودکردن اعضا: ☆", result)
        self.assertIn("دعوت اعضا: ★", result)
        self.assertIn("سنجاق پیام: ☆", result)
        self.assertNotIn("فعال", result)
        self.assertNotIn("غیرفعال", result)


if __name__ == "__main__":
    unittest.main()
