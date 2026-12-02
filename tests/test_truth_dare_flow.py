import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telegram import User

from pulse.games import truth_dare


class TruthDareSetupFlowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        truth_dare.GAMES.clear()
        self.player = User(id=101, first_name="Tester", is_bot=False)
        self.game = {
            "phase": "setup",
            "owner_id": self.player.id,
            "players": [self.player],
            "mode": None,
            "count": None,
            "delivery": None,
            "panel_id": 555,
            "progress": {},
            "started": False,
        }
        truth_dare.GAMES[-100123] = self.game
        self.context = SimpleNamespace(bot=object())

    def tearDown(self):
        truth_dare.GAMES.clear()

    def update_for(self, callback_data):
        query = SimpleNamespace(
            data=callback_data,
            message=SimpleNamespace(
                chat=SimpleNamespace(id=-100123),
                message_id=555,
            ),
            from_user=self.player,
            answer=AsyncMock(),
        )
        return SimpleNamespace(callback_query=query), query

    async def test_mode_count_and_delivery_advance_to_lobby(self):
        with patch("pulse.games.truth_dare.edit_panel", new_callable=AsyncMock) as edit:
            update, query = self.update_for("td:m:positive")
            await truth_dare.truthdare_callback(update, self.context)
            self.assertEqual(self.game["phase"], "count")
            self.assertEqual(self.game["mode"], "positive")
            query.answer.assert_awaited_once()
            self.assertIn("تعداد سؤال", edit.await_args.args[3])

            update, query = self.update_for("td:c:10")
            await truth_dare.truthdare_callback(update, self.context)
            self.assertEqual(self.game["phase"], "delivery")
            self.assertEqual(self.game["count"], 10)
            query.answer.assert_awaited_once()
            self.assertIn("کجا ارسال", edit.await_args.args[3])

            update, query = self.update_for("td:d:group")
            await truth_dare.truthdare_callback(update, self.context)
            self.assertEqual(self.game["phase"], "lobby")
            self.assertEqual(self.game["delivery"], "group")
            self.assertEqual(self.game["progress"], {self.player.id: 0})
            query.answer.assert_awaited_once()
            self.assertIn("بازیکنان", edit.await_args.args[3])

    async def test_back_buttons_return_to_previous_setup_stage(self):
        with patch("pulse.games.truth_dare.edit_panel", new_callable=AsyncMock):
            self.game.update({"phase": "count", "mode": "ordinary"})
            update, query = self.update_for("td:back:m")
            await truth_dare.truthdare_callback(update, self.context)
            self.assertEqual(self.game["phase"], "setup")
            query.answer.assert_awaited_once()

            self.game.update({"phase": "delivery", "count": 5})
            update, query = self.update_for("td:back:c")
            await truth_dare.truthdare_callback(update, self.context)
            self.assertEqual(self.game["phase"], "count")
            query.answer.assert_awaited_once()

    async def test_callback_for_another_stage_is_rejected(self):
        self.game["phase"] = "count"
        update, query = self.update_for("td:d:group")
        await truth_dare.truthdare_callback(update, self.context)
        self.assertEqual(self.game["phase"], "count")
        query.answer.assert_awaited_once_with(
            "این انتخاب در این مرحله در دسترس نیست.", show_alert=True
        )


if __name__ == "__main__":
    unittest.main()
