"""Tests for optional voice-account environment configuration."""
import os
import unittest
from unittest.mock import patch

from pulse.voice.account import VoiceAccount


class VoiceConfigTests(unittest.TestCase):
    def test_missing_credentials_disables_voice_without_affecting_bot(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(VoiceAccount.from_env())

    def test_reads_credentials_from_environment(self):
        values = {"API_ID": "12345", "API_HASH": "0123456789abcdef0123456789abcdef", "TG_SESSION": "session-value"}
        with patch.dict(os.environ, values, clear=True):
            account = VoiceAccount.from_env()
        self.assertIsNotNone(account)
        self.assertEqual(account.api_id, 12345)
        self.assertEqual(account.api_hash, values["API_HASH"])
        self.assertEqual(account.session_string, "session-value")

    def test_rejects_non_numeric_api_id(self):
        values = {"API_ID": "not-a-number", "API_HASH": "0123456789abcdef0123456789abcdef", "TG_SESSION": "session"}
        with patch.dict(os.environ, values, clear=True):
            with self.assertRaises(RuntimeError):
                VoiceAccount.from_env()

    def test_rejects_malformed_api_hash(self):
        values = {"API_ID": "12345", "API_HASH": "not-a-real-hash", "TG_SESSION": "session"}
        with patch.dict(os.environ, values, clear=True):
            with self.assertRaises(RuntimeError):
                VoiceAccount.from_env()


if __name__ == "__main__":
    unittest.main()
