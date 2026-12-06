import unittest
from unittest.mock import AsyncMock, patch

from pulse import chat_ai


class ChatAITests(unittest.TestCase):
    def tearDown(self):
        chat_ai._SESSIONS.clear()

    def test_disabled_by_default(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(chat_ai.chat_ai_configured())

    def test_requires_all_dedicated_settings(self):
        env = {
            "PULSE_CHAT_AI_ENABLED": "true",
            "PULSE_CHAT_AI_API_KEY": "test-key",
            "PULSE_CHAT_AI_BASE_URL": "https://example.invalid/v1",
        }
        with patch.dict("os.environ", env, clear=True):
            self.assertFalse(chat_ai.chat_ai_configured())
            env["PULSE_CHAT_AI_MODEL"] = "test-model"
            with patch.dict("os.environ", env, clear=True):
                self.assertTrue(chat_ai.chat_ai_configured())

    def test_history_is_isolated_by_chat_and_user(self):
        chat_ai._SESSIONS[(1, 10)] = [{"role": "user", "content": "private"}]
        self.assertEqual(chat_ai._history_for((1, 10))[0]["content"], "private")
        self.assertEqual(chat_ai._history_for((2, 10)), [])
        self.assertEqual(chat_ai._history_for((1, 11)), [])

    def test_history_is_bounded(self):
        chat_ai._SESSIONS[(1, 1)] = [
            {"role": "user", "content": str(i)} for i in range(30)
        ]
        self.assertLessEqual(len(chat_ai._history_for((1, 1))), 12)


if __name__ == "__main__":
    unittest.main()
