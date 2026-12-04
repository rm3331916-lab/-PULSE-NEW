import unittest
from types import SimpleNamespace

from bot2_app import (
    MAIN_PANEL_ITEMS, LIST_PAGE_1, LIST_PAGE_2, main_keyboard,
    list_page_keyboard, settings_keyboard, admin_permission_line,
)


def labels(markup):
    return [button.text for row in markup.inline_keyboard for button in row]


def callbacks(markup):
    return [button.callback_data for row in markup.inline_keyboard for button in row]


class PanelNavigationTests(unittest.TestCase):
    def test_main_menu_exact_order(self):
        self.assertEqual(
            [label for label, _ in MAIN_PANEL_ITEMS],
            ["لیست ها", "DIGIANTI", "تنظیمات", "راهنما", "پشتیبانی", "سخنگو و فان", "تایید و بستن"],
        )
        self.assertEqual(len(labels(main_keyboard())), 7)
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

    def test_settings_menu(self):
        shown = labels(settings_keyboard())
        self.assertEqual(len(shown), 5)  # three settings + back + close
        self.assertTrue(any("تنظیمات اشتراک" in x for x in shown))
        self.assertTrue(any("دسترسی‌های اصلی" in x for x in shown))
        self.assertTrue(any("دسترسی مدیران" in x for x in shown))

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
