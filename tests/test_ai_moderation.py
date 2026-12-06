import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pulse.ai_moderation import (
    ai_moderation_configured,
    parse_ai_result,
    _moderation_result_to_ai,
    _local_text_result,
    _local_ocr_text,
)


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

    def test_dedicated_moderation_maps_threatening_harassment(self):
        result = SimpleNamespace(
            flagged=True,
            categories=SimpleNamespace(harassment_threatening=True),
            category_scores=SimpleNamespace(harassment_threatening=0.98),
        )
        parsed = _moderation_result_to_ai(result)
        self.assertEqual(parsed.category, "threat")
        self.assertGreaterEqual(parsed.confidence, 0.94)

    def test_dedicated_moderation_ignores_unflagged_content(self):
        result = SimpleNamespace(
            flagged=False,
            categories=SimpleNamespace(harassment=False),
            category_scores=SimpleNamespace(harassment=0.01),
        )
        self.assertIsNone(_moderation_result_to_ai(result))

    def test_local_text_moderation_works_without_api_key(self):
        with patch.dict("os.environ", {}, clear=True):
            spam = _local_text_result("درآمد تضمینی")
            ordinary = _local_text_result("سلام، روز خوبی داشته باشید")
        self.assertEqual(spam.category, "spam")
        self.assertGreaterEqual(spam.confidence, 0.94)
        self.assertIsNone(ordinary)

    def test_local_ocr_ignores_low_confidence_garbage(self):
        import sys
        fake_ocr = SimpleNamespace(
            Output=SimpleNamespace(DICT="dict"),
            image_to_data=lambda *args, **kwargs: {
                "text": ["سلام", "کصکش"],
                "conf": ["92", "20"],
            },
        )
        with patch.dict(sys.modules, {"pytesseract": fake_ocr}):
            extracted = _local_ocr_text([object()])
        self.assertEqual(extracted, "سلام")

    def test_dedicated_moderation_maps_sexual_content(self):
        result = SimpleNamespace(
            flagged=True,
            categories=SimpleNamespace(sexual=True),
            category_scores=SimpleNamespace(sexual=0.91),
        )
        parsed = _moderation_result_to_ai(result)
        self.assertEqual(parsed.category, "sexual_content")


if __name__ == "__main__":
    unittest.main()
