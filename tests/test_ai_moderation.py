import unittest
from unittest.mock import patch

from pulse.ai_moderation import ai_moderation_configured, parse_ai_result


class AIModerationTests(unittest.TestCase):
    def test_parse_valid_spam_result(self):
        result = parse_ai_result(
            '{"category":"spam","confidence":0.97,"reason":"Repeated unsolicited promotion"}'
        )
        self.assertIsNotNone(result)
        self.assertEqual(result.category, "spam")
        self.assertEqual(result.confidence, 0.97)

    def test_parse_rejects_unknown_category(self):
        self.assertIsNone(parse_ai_result('{"category":"fake_account","confidence":1}'))

    def test_parse_rejects_invalid_confidence(self):
        self.assertIsNone(parse_ai_result('{"category":"spam","confidence":2}'))

    def test_parse_rejects_invalid_json(self):
        self.assertIsNone(parse_ai_result("not json"))

    def test_api_key_presence_is_checked_without_exposing_value(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(ai_moderation_configured())
        with patch.dict("os.environ", {"OPENAI_API_KEY": "configured"}):
            self.assertTrue(ai_moderation_configured())


if __name__ == "__main__":
    unittest.main()
