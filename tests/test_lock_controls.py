import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import bot2_app


def buttons(markup):
    return [button for row in markup.inline_keyboard for button in row]


def fake_message(**overrides):
    values = {
        "forward_origin": None,
        "from_user": None,
        "sender_chat": None,
        "entities": None,
        "caption_entities": None,
        "text": None,
        "caption": None,
        "location": None,
        "venue": None,
        "contact": None,
        "photo": None,
        "video": None,
        "animation": None,
        "voice": None,
        "audio": None,
        "game": None,
        "sticker": None,
        "document": None,
        "via_bot": None,
        "video_note": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class LockPanelTests(unittest.TestCase):
    def test_five_pages_match_the_requested_categories(self):
        self.assertEqual(
            [[label for _, label in page] for page in bot2_app.LOCK_PAGES],
            [
                ["لینک", "فوروارد", "یوزرنیم", "هشتگ"],
                ["فارسی", "انگلیسی", "فحش", "موقعیت", "ایموجی"],
                ["متن", "کیف", "مخاطب", "عکس"],
                ["فیلم", "صدا", "موزیک", "بازی"],
                ["استیکر", "فایل", "اینلاین", "سلفی"],
            ],
        )

    def test_lock_buttons_use_filled_and_empty_stars_without_status_words(self):
        settings = {field: 0 for field in bot2_app.LOCK_ACTION_FIELDS.values()}
        settings["lock_link_action"] = 1
        markup = bot2_app.lock_page_keyboard(1, settings)
        labels = [button.text for button in buttons(markup)]
        self.assertIn("★", labels[0])
        self.assertIn("قفل لینک", labels[0])
        self.assertIn("حذف پیام", labels[0])
        self.assertIn("☆", labels[1])
        self.assertNotIn("فعال", " ".join(labels))
        self.assertNotIn("غیرفعال", " ".join(labels))
        self.assertEqual(buttons(markup)[-2].callback_data, "panel:settings")
        self.assertEqual(buttons(markup)[-1].callback_data, "lock:page:2")

    def test_page_five_has_no_next_button(self):
        markup = bot2_app.lock_page_keyboard(5, {})
        callbacks = [button.callback_data for button in buttons(markup)]
        self.assertIn("lock:page:4", callbacks)
        self.assertIn("panel:settings", callbacks)
        self.assertFalse(any(value == "lock:page:6" for value in callbacks))

    def test_action_selector_has_all_five_actions(self):
        markup = bot2_app.lock_action_keyboard("link", 1)
        callbacks = [button.callback_data for button in buttons(markup)]
        self.assertEqual(
            callbacks[:5],
            [
                "lock:select:link:off:1",
                "lock:select:link:delete:1",
                "lock:select:link:ban:1",
                "lock:select:link:warn:1",
                "lock:select:link:mute:1",
            ],
        )
        self.assertEqual(callbacks[-1], "lock:page:1")

    def test_matching_returns_specific_and_broad_categories(self):
        matches = bot2_app.message_lock_matches(fake_message(text="سلام https://t.me/example"), "سلام https://t.me/example")
        self.assertIn("link", matches)
        self.assertIn("persian", matches)
        self.assertIn("english", matches)
        self.assertIn("text", matches)

    def test_username_lock_detects_real_telegram_username_formats(self):
        cases = [
            ("@A2HAD5", "username"),
            ("سلام @A2HAD5", "username"),
            ("یوزرنیم:@A2HAD5!", "username"),
            ("(@A2HAD5)", "username"),
            ("@Im_moodi_mm", "username"),
            ("متن @Im_moodi_mm متن", "username"),
            ("@Im_moodi_mm\\u200b", "username"),
            ("@digiantiapi1bot", "username"),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertIn(expected, bot2_app.message_lock_matches(fake_message(text=value), value))

    def test_username_lock_ignores_senders_own_profile_username(self):
        sender = SimpleNamespace(username="A2HAD5")
        message = fake_message(from_user=sender, text="سلام، حال شما چطوره؟")
        self.assertNotIn("username", bot2_app.message_lock_matches(message, "سلام، حال شما چطوره؟"))

    def test_username_lock_ignores_sender_chat_username(self):
        sender_chat = SimpleNamespace(username="PublicGroup")
        message = fake_message(sender_chat=sender_chat, text="پیام معمولی")
        self.assertNotIn("username", bot2_app.message_lock_matches(message, "پیام معمولی"))

    def test_username_lock_still_detects_other_users_username_in_message(self):
        sender = SimpleNamespace(username="messageauthor")
        value = "این شخص رو ببین @A2HAD5"
        message = fake_message(from_user=sender, text=value)
        self.assertIn("username", bot2_app.message_lock_matches(message, value))

    def test_username_lock_uses_each_selected_action(self):
        matches = ["username", "persian", "text"]
        for action in (1, 2, 3, 4):
            with self.subTest(action=action):
                current = {"lock_username_action": action, "lock_persian_action": 1, "lock_text_action": 1}
                self.assertEqual(
                    bot2_app.select_message_lock_action(matches, current),
                    ("username", action),
                )

    def test_umbrella_media_lock_does_not_block_normal_telegram_stickers_or_gifs(self):
        cases = [
            fake_message(sticker=object()),
            fake_message(animation=object()),
            fake_message(photo=[object()]),
        ]
        for message in cases:
            with self.subTest(message=message):
                matches = bot2_app.message_lock_matches(message, "")
                # The umbrella media action is not a media-type match. Only the
                # content scanner may act when lock_media_action is selected.
                reason, action = bot2_app.select_message_lock_action(
                    matches, {"lock_media_action": 1}
                )
                self.assertIsNone(reason)
                self.assertEqual(action, 0)

    def test_sticker_lock_detects_static_and_animated_stickers_and_uses_selected_action(self):
        message = fake_message(sticker=object())
        self.assertIn("sticker", bot2_app.message_lock_matches(message, ""))
        for action in (1, 2, 3, 4):
            with self.subTest(action=action):
                self.assertEqual(
                    bot2_app.select_message_lock_action(
                        ["sticker"], {"lock_sticker_action": action}
                    ),
                    ("sticker", action),
                )
        self.assertEqual(
            bot2_app.select_message_lock_action(
                ["sticker"], {"lock_sticker_action": 0}
            ),
            (None, 0),
        )

    def test_sticker_enable_preserves_action_selected_in_lock_settings(self):
        message = SimpleNamespace(reply_text=AsyncMock())
        update = SimpleNamespace(
            effective_chat=SimpleNamespace(id=-100123, type=bot2_app.ChatType.SUPERGROUP),
            effective_message=message,
        )
        bot = SimpleNamespace(
            id=999,
            get_chat_member=AsyncMock(return_value=SimpleNamespace(
                status=bot2_app.ChatMemberStatus.ADMINISTRATOR,
                can_restrict_members=True,
                can_delete_messages=True,
            )),
        )
        context = SimpleNamespace(bot=bot)
        with patch.object(bot2_app, "require_admin", new=AsyncMock(return_value=True)), \
             patch.object(bot2_app, "settings", return_value={"lock_sticker_action": 4}), \
             patch.object(bot2_app, "set_lock_action") as save_action:
            asyncio.run(bot2_app.sticker_lock_enable_command(update, context))
        save_action.assert_not_called()
        message.reply_text.assert_awaited_once()

    def test_sticker_lock_commands_and_help_entry_are_registered(self):
        self.assertEqual(bot2_app.resolve_text_alias("قفل استیکر"), ("sticker_enable", []))
        self.assertEqual(bot2_app.resolve_text_alias("بازکردن استیکر"), ("sticker_disable", []))
        help_entry = next(body for title, body in bot2_app.HELP_PAGES if title == "قفل استیکر")
        self.assertIn("قفل استیکر", help_entry)
        self.assertIn("بازکردن استیکر", help_entry)
        self.assertIn("صفحه پنجم", help_entry)
        self.assertIn("حالت انتخاب شده در تنظیمات قفل‌ها", help_entry)

    def test_username_lock_can_be_disabled(self):
        matches = ["username"]
        self.assertEqual(
            bot2_app.select_message_lock_action(matches, {"lock_username_action": 0}),
            (None, 0),
        )

    def test_persian_username_aliases_resolve_to_english_command(self):
        self.assertEqual(bot2_app.resolve_text_alias("قفل یوزرنیم"), ("username_enable", []))
        self.assertEqual(bot2_app.resolve_text_alias("قفل_یوزرنیم"), ("username_enable", []))

    def test_username_lock_takes_priority_over_broader_matching_locks(self):
        matches = ["link", "username", "persian", "text"]
        reordered = ["username"] + [key for key in matches if key != "username"]
        current = {
            "lock_link_action": 1,
            "lock_username_action": 4,
            "lock_persian_action": 2,
            "lock_text_action": 3,
        }
        self.assertEqual(
            bot2_app.select_message_lock_action(reordered, current),
            ("username", 4),
        )

    def test_lock_action_notices_describe_link_mute_and_ban(self):
        user = SimpleNamespace(id=123456, full_name="Test User", username="testuser")
        mute_notice = bot2_app.lock_action_notice(user, "link", 4)
        ban_notice = bot2_app.lock_action_notice(user, "link", 2)
        self.assertIn("لینک‌های نامناسب", mute_notice)
        self.assertIn("۱۰ دقیقه سکوت شد", mute_notice)
        self.assertIn("لینک‌های نامناسب", ban_notice)
        self.assertIn("از گروه مسدود شد", ban_notice)

    def test_link_warning_notice_includes_persian_warning_count(self):
        user = SimpleNamespace(id=123456, full_name="Test User", username="testuser")
        notice = bot2_app.lock_warning_text(user, "link", 2)
        self.assertIn("لینک‌های نامناسب", notice)
        self.assertIn("تعداد اخطار: ۲", notice)

    def test_username_lock_does_not_match_sender_without_username(self):
        sender = SimpleNamespace(username=None)
        message = fake_message(from_user=sender, text="سلام")
        self.assertNotIn("username", bot2_app.message_lock_matches(message, "سلام"))

    def test_username_lock_ignores_sender_chat_username(self):
        sender_chat = SimpleNamespace(username="PublicGroup")
        message = fake_message(sender_chat=sender_chat, text="پیام از طرف گروه")
        self.assertNotIn("username", bot2_app.message_lock_matches(message, "پیام از طرف گروه"))

    def test_username_lock_handles_tuple_entities_from_telegram(self):
        entity = bot2_app.MessageEntity(type=bot2_app.MessageEntity.MENTION, offset=0, length=7)
        message = fake_message(text="@A2HAD5", entities=(entity,), caption_entities=())
        self.assertIn("username", bot2_app.message_lock_matches(message, "@A2HAD5"))

    def test_username_lock_handles_mixed_tuple_and_list_entities(self):
        entity = bot2_app.MessageEntity(type=bot2_app.MessageEntity.MENTION, offset=0, length=7)
        message = fake_message(text="@A2HAD5", entities=(entity,), caption_entities=[entity])
        self.assertIn("username", bot2_app.message_lock_matches(message, "@A2HAD5"))

    def test_username_lock_detects_telegram_mention_entity(self):
        entity = bot2_app.MessageEntity(type=bot2_app.MessageEntity.MENTION, offset=0, length=7)
        message = fake_message(text="@A2HAD5", entities=[entity])
        self.assertIn("username", bot2_app.message_lock_matches(message, "@A2HAD5"))

    def test_username_lock_detects_text_mention_entity(self):
        entity = bot2_app.MessageEntity(type=bot2_app.MessageEntity.TEXT_MENTION, offset=0, length=6)
        message = fake_message(text="کاربر", entities=[entity])
        self.assertIn("username", bot2_app.message_lock_matches(message, "کاربر"))

    def test_username_lock_detects_clickable_telegram_profile_link(self):
        entity = bot2_app.MessageEntity(
            type=bot2_app.MessageEntity.TEXT_LINK,
            offset=0,
            length=6,
            url="https://t.me/A2HAD5",
        )
        message = fake_message(text="A2HAD5", entities=[entity])
        self.assertIn("username", bot2_app.message_lock_matches(message, "A2HAD5"))

    def test_username_lock_detects_raw_telegram_profile_url(self):
        value = "https://t.me/A2HAD5"
        self.assertIn("username", bot2_app.message_lock_matches(fake_message(text=value), value))

    def test_username_lock_does_not_treat_invite_link_as_profile_username(self):
        value = "https://t.me/+inviteCode"
        self.assertNotIn("username", bot2_app.message_lock_matches(fake_message(text=value), value))

    def test_profanity_matching_avoids_common_word_false_positive(self):
        self.assertNotIn("profanity", bot2_app.message_lock_matches(fake_message(text="کسی"), "کسی"))
        self.assertIn("profanity", bot2_app.message_lock_matches(fake_message(text="کصکش"), "کصکش"))

    def test_each_message_media_type_has_a_lock_match(self):
        cases = [
            ({"forward_origin": object()}, "forward"),
            ({"contact": object()}, "contact"),
            ({"photo": [object()]}, "photo"),
            ({"video": object()}, "video"),
            ({"voice": object()}, "voice"),
            ({"audio": object()}, "music"),
            ({"game": object()}, "game"),
            ({"sticker": object()}, "sticker"),
            ({"document": object()}, "file"),
            ({"via_bot": object()}, "inline"),
            ({"video_note": object()}, "selfie"),
            ({"location": object()}, "location"),
        ]
        for fields, expected in cases:
            with self.subTest(expected=expected):
                self.assertIn(expected, bot2_app.message_lock_matches(fake_message(**fields), ""))

    def test_actions_are_saved_per_group_and_link_starts_on_delete(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "locks.sqlite3"
            with patch.object(bot2_app, "DB_PATH", database):
                bot2_app.init_db()
                bot2_app.ensure_group(-100123, "test")
                self.assertEqual(bot2_app.settings(-100123)["lock_link_action"], 1)
                self.assertEqual(bot2_app.settings(-100123)["lock_forward_action"], 0)
                self.assertEqual(bot2_app.settings(-100123)["lock_username_action"], 1)
                bot2_app.set_lock_action(-100123, "forward", 4)
                saved = bot2_app.settings(-100123)
                self.assertEqual(saved["lock_forward_action"], 4)
                self.assertEqual(saved["lock_forward"], 1)
                bot2_app.set_lock_action(-100123, "username", 0)
                self.assertEqual(bot2_app.settings(-100123)["lock_username_action"], 0)
                # Re-running schema initialization must preserve an intentional off setting.
                bot2_app.init_db()
                self.assertEqual(bot2_app.settings(-100123)["lock_username_action"], 0)


    def test_ai_and_bot_protection_settings_have_safe_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "security.sqlite3"
            with patch.object(bot2_app, "DB_PATH", database):
                bot2_app.init_db()
                bot2_app.ensure_group(-100123, "test")
                saved = bot2_app.settings(-100123)
                self.assertEqual(saved["ai_moderation"], 1)
                self.assertEqual(saved["auto_kick_bots"], 1)

    def test_target_or_silent_allows_non_admin_telegram_bot(self):
        target = SimpleNamespace(id=456, is_bot=True, full_name="Group Helper", username="helperbot")
        message = SimpleNamespace(reply_text=AsyncMock())
        update = SimpleNamespace(
            effective_message=message,
            effective_chat=SimpleNamespace(id=-100123),
            effective_user=SimpleNamespace(id=111),
        )
        context = SimpleNamespace(args=[], bot=SimpleNamespace())
        with patch.object(bot2_app, "require_admin", new=AsyncMock(return_value=True)), \
             patch.object(bot2_app, "resolve_target", new=AsyncMock(return_value=target)):
            result = asyncio.run(
                bot2_app.target_or_silent(update, context, protect_group_admins=False)
            )
        self.assertIs(result, target)
        message.reply_text.assert_not_awaited()

    def test_target_or_silent_still_protects_admin_bot_accounts(self):
        target = SimpleNamespace(id=456, is_bot=True, full_name="Admin Helper", username="adminhelperbot")
        message = SimpleNamespace(reply_text=AsyncMock())
        update = SimpleNamespace(
            effective_message=message,
            effective_chat=SimpleNamespace(id=-100123),
            effective_user=SimpleNamespace(id=111),
        )
        bot = SimpleNamespace(
            get_chat_member=AsyncMock(return_value=SimpleNamespace(
                status=bot2_app.ChatMemberStatus.ADMINISTRATOR
            ))
        )
        context = SimpleNamespace(args=[], bot=bot)
        with patch.object(bot2_app, "require_admin", new=AsyncMock(return_value=True)), \
             patch.object(bot2_app, "resolve_target", new=AsyncMock(return_value=target)):
            result = asyncio.run(
                bot2_app.target_or_silent(update, context, protect_group_admins=True)
            )
        self.assertIsNone(result)
        message.reply_text.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
