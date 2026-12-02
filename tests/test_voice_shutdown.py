"""Regression tests for PyTgCalls shutdown compatibility."""
import unittest

from pulse.voice.account import VoiceAccount


class FakeCalls:
    def __init__(self):
        self.left = []

    async def leave_call(self, chat_id):
        self.left.append(chat_id)


class FakeClient:
    def __init__(self):
        self.disconnected = False

    async def disconnect(self):
        self.disconnected = True


class VoiceShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_close_leaves_active_calls_without_global_stop_method(self):
        account = VoiceAccount(123, "0" * 32, "session")
        calls = FakeCalls()
        client = FakeClient()
        account.calls = calls
        account.client = client
        account.started = True
        account._active_chats.add(-100123)

        await account.close()

        self.assertEqual(calls.left, [-100123])
        self.assertTrue(client.disconnected)
        self.assertFalse(account.started)
        self.assertIsNone(account.calls)
        self.assertIsNone(account.client)

    async def test_close_without_active_calls_disconnects_client(self):
        account = VoiceAccount(123, "0" * 32, "session")
        client = FakeClient()
        account.client = client

        await account.close()

        self.assertTrue(client.disconnected)
        self.assertFalse(account.started)


if __name__ == "__main__":
    unittest.main()
