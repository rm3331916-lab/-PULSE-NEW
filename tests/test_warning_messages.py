import unittest
from types import SimpleNamespace

import bot2_app


class LockWarningMessageTests(unittest.TestCase):
    def setUp(self):
        self.user = SimpleNamespace(id=123456, full_name="کاربر آزمایشی", username="test_user")

    def test_warning_names_the_exact_lock_and_count(self):
        message = bot2_app.lock_warning_text(self.user, "username", 1)
        self.assertIn("tg://user?id=123456", message)
        self.assertIn("کاربر آزمایشی", message)
        self.assertIn("به دلیل قفل یوزرنیم اخطار گرفت", message)
        self.assertIn("تعداد اخطار: ۱", message)

    def test_third_warning_says_member_was_removed(self):
        message = bot2_app.lock_warning_text(self.user, "username", 3, kicked=True)
        self.assertIn("به دلیل قفل یوزرنیم اخطار گرفت", message)
        self.assertIn("تعداد اخطار: ۳", message)
        self.assertIn("از گروه اخراج شد", message)

    def test_failed_third_warning_explains_missing_permission(self):
        message = bot2_app.lock_warning_text(self.user, "forward", 3, kick_failed=True)
        self.assertIn("به دلیل قفل فوروارد اخطار گرفت", message)
        self.assertIn("تعداد اخطار: ۳", message)
        self.assertIn("اخراج از گروه انجام نشد", message)


if __name__ == "__main__":
    unittest.main()
