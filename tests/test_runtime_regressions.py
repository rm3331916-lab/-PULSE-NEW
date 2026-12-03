"""Regression tests for startup and subscription/private-delivery fixes."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telegram import User
from telegram.error import Forbidden

import bot
import bot2_app
from pulse.games import truth_dare


class StartupRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_optional_command_menu_failure_does_not_abort_post_init(self):
        app = SimpleNamespace()
        with patch("bot.register_group_commands", new_callable=AsyncMock,
                   side_effect=RuntimeError("temporary API failure")) as register:
            with patch("bot.start_voice_account", new_callable=AsyncMock) as voice:
                await bot.post_init(app)
        register.assert_awaited_once_with(app)
        voice.assert_awaited_once_with(app)


class SubscriptionRegressionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db_path = bot2_app.DB_PATH
        bot2_app.DB_PATH = Path(self.temp.name) / "pulse.sqlite3"
        bot2_app.init_db()

    def tearDown(self):
        bot2_app.DB_PATH = self.old_db_path
        self.temp.cleanup()

    async def test_owner_granted_subscription_activates_group(self):
        expiry = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        with bot2_app.db() as conn:
            conn.execute(
                "INSERT INTO subscriptions(chat_id,plan,expires_at) VALUES(?,?,?)",
                (-100123, "premium", expiry),
            )
            conn.commit()
        self.assertTrue(await bot2_app.is_group_installed(-100123))

    async def test_expired_subscription_is_inactive(self):
        expiry = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        with bot2_app.db() as conn:
            conn.execute(
                "INSERT INTO subscriptions(chat_id,plan,expires_at) VALUES(?,?,?)",
                (-100123, "premium", expiry),
            )
            conn.commit()
        self.assertFalse(await bot2_app.is_group_installed(-100123))

    async def test_revoke_removes_installation_and_disables_group(self):
        expiry = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        with bot2_app.db() as conn:
            conn.execute(
                "INSERT INTO subscriptions(chat_id,plan,expires_at) VALUES(?,?,?)",
                (-100123, "premium", expiry),
            )
            conn.execute(
                "INSERT INTO group_installations(chat_id,plan,installed_at,expires_at,installed_by) "
                "VALUES(?,?,?,?,?)",
                (-100123, "premium", datetime.now(timezone.utc).isoformat(), expiry, 42),
            )
            conn.commit()
        update = SimpleNamespace(
            effective_user=SimpleNamespace(id=bot2_app.OWNER_ID),
            effective_message=SimpleNamespace(reply_text=AsyncMock()),
        )
        context = SimpleNamespace(args=["-100123"])
        with patch.object(bot2_app, "is_owner", return_value=True):
            await bot2_app.revoke_command(update, context)
        self.assertFalse(await bot2_app.is_group_installed(-100123))


class PrivateTruthDareRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_private_delivery_never_leaks_question_to_group(self):
        player = User(id=101, first_name="Tester", is_bot=False)
        game_state = {
            "players": [player],
            "current_user": player.id,
            "current_type": "truth",
            "current_question": "PRIVATE-QUESTION-MUST-NOT-LEAK",
            "delivery": "private",
            "progress": {player.id: 0},
            "count": 5,
            "mode": "ordinary",
            "panel_id": 555,
        }
        bot_api = SimpleNamespace(
            send_message=AsyncMock(side_effect=Forbidden("private chat is closed"))
        )
        context = SimpleNamespace(bot=bot_api)
        with patch("pulse.games.truth_dare.edit_panel", new_callable=AsyncMock) as edit:
            await truth_dare._ask(-100123, game_state, context)
        displayed_text = edit.await_args.args[3]
        self.assertNotIn("PRIVATE-QUESTION-MUST-NOT-LEAK", displayed_text)
        self.assertIn("برای حفظ حریم خصوصی", displayed_text)
        self.assertTrue(game_state["private_delivery_failed"])



class PanelLayoutRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_main_panel_does_not_show_digianti(self):
        markup = bot2_app.main_keyboard()
        callbacks = [button.callback_data for row in markup.inline_keyboard for button in row]
        labels = [button.text for row in markup.inline_keyboard for button in row]
        self.assertNotIn("panel:digianti", callbacks)
        self.assertFalse(any("DIGIANTI" in label.upper() for label in labels))

    async def _callbacks_for(self, section):
        bot2_app.init_db()
        update = SimpleNamespace(
            effective_chat=SimpleNamespace(id=123, type=bot2_app.ChatType.PRIVATE),
            effective_user=SimpleNamespace(id=101, full_name="Tester"),
            callback_query=None,
            effective_message=SimpleNamespace(reply_text=AsyncMock()),
        )
        await bot2_app.show_panel(update, SimpleNamespace(), section)
        markup = update.effective_message.reply_text.await_args.kwargs["reply_markup"]
        return {
            button.callback_data
            for row in markup.inline_keyboard
            for button in row
            if button.callback_data
        }

    async def test_first_requested_lists_page_is_present(self):
        callbacks = await self._callbacks_for("lists:1")
        self.assertTrue({
            "do:config", "do:night_mode", "do:owners", "do:admins",
            "do:special_members", "do:warnings", "do:banned", "do:muted",
            "stats:view:admins", "panel:lists:2", "panel:home",
        }.issubset(callbacks))

    async def test_second_requested_lists_page_is_present(self):
        callbacks = await self._callbacks_for("lists:2")
        self.assertTrue({
            "do:invite", "do:rules", "do:join_exempt", "do:group_info",
            "stats:home", "do:add_stats", "do:single_list", "do:add_exempt",
            "do:blocked_join", "do:filters", "panel:lists:1", "panel:home",
        }.issubset(callbacks))


class PanelSettingsRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_lock_pages_render_all_five_sections(self):
        for page, expected in {
            1: {"flag:lock_username", "flag:lock_hashtag"},
            2: {"flag:lock_persian", "flag:lock_english", "flag:lock_profanity",
                "flag:lock_location", "flag:lock_emoji"},
            3: {"flag:lock_text", "flag:lock_animation", "flag:lock_contact", "flag:lock_photo"},
            4: {"flag:lock_video", "flag:lock_audio", "flag:lock_music", "flag:lock_game",
                "flag:lock_links", "flag:lock_forward", "mode:link", "mode:forward"},
            5: {"flag:lock_sticker", "flag:lock_document", "flag:lock_inline", "flag:lock_selfie"},
        }.items():
            callbacks = await PanelLayoutRegressionTests()._callbacks_for(f"locks:{page}")
            self.assertTrue(expected.issubset(callbacks), f"lock page {page} is incomplete")

    def test_persian_profanity_matcher_uses_normalized_text(self):
        self.assertTrue(bot2_app.contains_persian_profanity("این یک ک ص است"))
        self.assertFalse(bot2_app.contains_persian_profanity("سلام، روز خوبی داشته باشی"))

    async def test_settings_pages_one_to_three_render(self):
        for page in (1, 2, 3):
            callbacks = await PanelLayoutRegressionTests()._callbacks_for(f"settings:{page}")
            self.assertTrue(any(value.startswith("flag:") for value in callbacks))

    async def test_group_lock_pages_are_explicitly_non_operational(self):
        callbacks = await PanelLayoutRegressionTests()._callbacks_for("grouplocks:1")
        self.assertIn("unsupported:grouplock", callbacks)



class RuntimeLockTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db_path = bot2_app.DB_PATH
        bot2_app.DB_PATH = Path(self.temp.name) / "locks.sqlite3"
        bot2_app.init_db()

    def tearDown(self):
        bot2_app.DB_PATH = self.old_db_path
        self.temp.cleanup()

    async def _run_text_lock(self, text):
        user = User(id=77, first_name="Member", is_bot=False)
        message = SimpleNamespace(text=text, caption=None, delete=AsyncMock())
        update = SimpleNamespace(
            effective_message=message,
            effective_chat=SimpleNamespace(id=-100123, title="Test", type=bot2_app.ChatType.SUPERGROUP),
            effective_user=user,
        )
        context = SimpleNamespace(bot=SimpleNamespace())
        with patch("bot2_app.is_group_installed", new_callable=AsyncMock, return_value=True), \
             patch("bot2_app.settings", return_value={"anti_flood": 0, "lock_links": 0, "lock_forward": 0, "anti_spam": 0}), \
             patch("bot2_app.get_panel_flags", return_value={"lock_text": 1}), \
             patch("bot2_app.cached_admin_ids", new_callable=AsyncMock, return_value=set()):
            await bot2_app.moderation_handler(update, context)
        return message

    async def test_enabled_text_lock_deletes_regular_text(self):
        message = await self._run_text_lock("سلام")
        message.delete.assert_awaited_once()

    async def test_enabled_text_lock_does_not_delete_slash_commands(self):
        message = await self._run_text_lock("/help")
        message.delete.assert_not_awaited()


class ChannelMembershipGateTests(unittest.IsolatedAsyncioTestCase):
    async def _run_gate(self, text):
        update = SimpleNamespace(
            effective_chat=SimpleNamespace(id=-100123, type=bot2_app.ChatType.SUPERGROUP),
            effective_user=SimpleNamespace(id=77),
            effective_message=SimpleNamespace(text=text, reply_text=AsyncMock()),
        )
        bot_api = SimpleNamespace(
            get_chat_member=AsyncMock(return_value=SimpleNamespace(status=bot2_app.ChatMemberStatus.ADMINISTRATOR))
        )
        context = SimpleNamespace(bot=bot_api)
        with patch("bot2_app.is_group_installed", new_callable=AsyncMock, return_value=True), \
             patch("bot2_app.is_channel_member", new_callable=AsyncMock, return_value=True) as channel_check:
            await bot2_app.preinstall_gate(update, context)
        return channel_check

    async def test_game_voice_and_basic_commands_do_not_require_channel_membership(self):
        for command in ("/truthdare", "/voicetest", "/voicestop", "/groupid", "/help", "راهنما", "/ping", "/id"):
            channel_check = await self._run_gate(command)
            channel_check.assert_not_awaited()

    async def test_ping_does_not_require_channel_membership(self):
        message = SimpleNamespace(reply_text=AsyncMock())
        update = SimpleNamespace(
            effective_chat=SimpleNamespace(id=-100123, type=bot2_app.ChatType.SUPERGROUP),
            effective_message=message,
        )
        with patch("bot2_app.is_group_installed", new_callable=AsyncMock, return_value=True), \
             patch("bot2_app.is_group_admin", new_callable=AsyncMock, return_value=True):
            await bot2_app.ping(update, SimpleNamespace())
        message.reply_text.assert_awaited_once_with("PULSE BOT 2: اتصال برقرار است.")

    async def test_ordinary_group_members_do_not_need_channel_membership(self):
        update = SimpleNamespace(
            effective_chat=SimpleNamespace(id=-100123, type=bot2_app.ChatType.SUPERGROUP),
            effective_user=SimpleNamespace(id=77),
            effective_message=SimpleNamespace(text="/warn 123", reply_text=AsyncMock()),
        )
        context = SimpleNamespace(bot=SimpleNamespace(
            get_chat_member=AsyncMock(return_value=SimpleNamespace(status=bot2_app.ChatMemberStatus.MEMBER))
        ))
        with patch("bot2_app.is_group_installed", new_callable=AsyncMock, return_value=True), \
             patch("bot2_app.is_channel_member", new_callable=AsyncMock, return_value=False) as channel_check:
            await bot2_app.preinstall_gate(update, context)
        channel_check.assert_not_awaited()

    async def test_admin_without_channel_membership_is_stopped(self):
        update = SimpleNamespace(
            effective_chat=SimpleNamespace(id=-100123, type=bot2_app.ChatType.SUPERGROUP),
            effective_user=SimpleNamespace(id=77),
            effective_message=SimpleNamespace(text="/warn 123", reply_text=AsyncMock()),
        )
        context = SimpleNamespace(bot=SimpleNamespace(
            get_chat_member=AsyncMock(return_value=SimpleNamespace(status=bot2_app.ChatMemberStatus.ADMINISTRATOR))
        ))
        with patch("bot2_app.is_group_installed", new_callable=AsyncMock, return_value=True), \
             patch("bot2_app.is_channel_member", new_callable=AsyncMock, return_value=False), \
             patch("bot2_app.channel_join_prompt", new_callable=AsyncMock) as prompt:
            with self.assertRaises(bot2_app.ApplicationHandlerStop):
                await bot2_app.preinstall_gate(update, context)
        prompt.assert_awaited_once_with(update.effective_message)

    async def test_management_commands_require_channel_membership(self):
        for command in ("/warn 123", "/panel", "اخطار 123", "پنل"):
            channel_check = await self._run_gate(command)
            channel_check.assert_awaited_once()


class GlobalGroupLockTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db_path = bot2_app.DB_PATH
        bot2_app.DB_PATH = Path(self.temp.name) / "group-lock.sqlite3"
        bot2_app.init_db()

    def tearDown(self):
        bot2_app.DB_PATH = self.old_db_path
        self.temp.cleanup()

    async def test_group_lock_blocks_members_and_unlock_restores_previous_permissions(self):
        original = bot2_app.ChatPermissions(
            can_send_messages=True,
            can_send_photos=True,
            can_send_documents=False,
        )
        bot_api = SimpleNamespace(
            get_chat=AsyncMock(return_value=SimpleNamespace(permissions=original)),
            set_chat_permissions=AsyncMock(),
        )

        locked = await bot2_app.toggle_group_lock(-100123, bot_api)
        self.assertTrue(locked)
        locked_permissions = bot_api.set_chat_permissions.await_args_list[0].kwargs["permissions"]
        self.assertFalse(locked_permissions.can_send_messages)
        self.assertTrue(bot2_app.get_group_lock_state(-100123)[0])

        unlocked = await bot2_app.toggle_group_lock(-100123, bot_api)
        self.assertFalse(unlocked)
        restored = bot_api.set_chat_permissions.await_args_list[1].kwargs["permissions"]
        self.assertTrue(restored.can_send_messages)
        self.assertTrue(restored.can_send_photos)
        self.assertFalse(restored.can_send_documents)
        self.assertFalse(bot2_app.get_group_lock_state(-100123)[0])
        self.assertEqual(bot_api.set_chat_permissions.await_count, 2)

    async def test_group_lock_requires_original_permissions_before_locking(self):
        bot_api = SimpleNamespace(
            get_chat=AsyncMock(return_value=SimpleNamespace(permissions=None)),
            set_chat_permissions=AsyncMock(),
        )
        with self.assertRaises(ValueError):
            await bot2_app.toggle_group_lock(-100123, bot_api)
        bot_api.set_chat_permissions.assert_not_awaited()
        self.assertFalse(bot2_app.get_group_lock_state(-100123)[0])

    async def test_settings_panel_has_global_group_lock_control(self):
        update = SimpleNamespace(
            effective_chat=SimpleNamespace(id=123, type=bot2_app.ChatType.PRIVATE),
            effective_user=SimpleNamespace(id=101, full_name="Tester"),
            callback_query=None,
            effective_message=SimpleNamespace(reply_text=AsyncMock()),
        )
        await bot2_app.show_panel(update, SimpleNamespace(), "settings:1")
        markup = update.effective_message.reply_text.await_args.kwargs["reply_markup"]
        buttons = [button for row in markup.inline_keyboard for button in row]
        lock_button = next(button for button in buttons if button.callback_data == "group_lock:toggle")
        self.assertIn("قفل گروه", lock_button.text)

if __name__ == "__main__":
    unittest.main()
