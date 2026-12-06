import io
import os
import unittest
from unittest.mock import patch

from PIL import Image

from types import SimpleNamespace

from pulse.ai_moderation import (
    _decode_media_frames, _image_moderation_flagged, _sample_frame_indexes,
    image_contains_profanity,
)


class MediaRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_video_video_note_and_mp4_document_use_video_decoder(self):
        class FakeTelegramFile:
            async def download_as_bytearray(self):
                return bytearray(b"video-bytes")

        class FakeBot:
            def __init__(self):
                self.requested_file_ids = []

            async def get_file(self, file_id):
                self.requested_file_ids.append(file_id)
                return FakeTelegramFile()

        bot = FakeBot()
        frame = Image.new("RGB", (16, 16), "white")
        cases = (
            ("video", SimpleNamespace(file_id="video-id")),
            ("video_note", SimpleNamespace(file_id="video-note-id")),
            ("document", SimpleNamespace(file_id="document-id", mime_type="video/mp4")),
        )
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}), \
             patch("pulse.ai_moderation._decode_media_frames", return_value=[frame]) as decode, \
             patch("pulse.ai_moderation._local_ocr_text", return_value=""):
            for field, payload in cases:
                message = SimpleNamespace(
                    caption="", photo=None, animation=None, sticker=None,
                    document=None, video=None, video_note=None,
                )
                setattr(message, field, payload)
                self.assertFalse(await image_contains_profanity(bot, message))

        self.assertEqual(bot.requested_file_ids, ["video-id", "video-note-id", "document-id"])
        self.assertEqual(decode.call_count, 3)
        self.assertTrue(all(call.args == (b"video-bytes", True, False) for call in decode.call_args_list))


class MediaSpamOcrTests(unittest.IsolatedAsyncioTestCase):
    async def test_spam_text_inside_photo_is_detected_without_api_key(self):
        class FakeTelegramFile:
            async def download_as_bytearray(self):
                return bytearray(b"image-bytes")

        class FakeBot:
            async def get_file(self, file_id):
                return FakeTelegramFile()

        message = SimpleNamespace(
            caption="", photo=[SimpleNamespace(file_id="photo-id")],
            animation=None, sticker=None, video=None, video_note=None, document=None,
        )
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}), \
             patch("pulse.ai_moderation._decode_media_frames", return_value=[object()]), \
             patch("pulse.ai_moderation._local_ocr_text", return_value="Guaranteed crypto profit https://example.invalid"):
            self.assertTrue(await image_contains_profanity(FakeBot(), message, spam_only=True))

    async def test_spam_text_inside_gif_animation_is_detected(self):
        class FakeTelegramFile:
            async def download_as_bytearray(self):
                return bytearray(b"animation-bytes")

        class FakeBot:
            async def get_file(self, file_id):
                return FakeTelegramFile()

        message = SimpleNamespace(
            caption="", photo=None,
            animation=SimpleNamespace(file_id="animation-id"),
            sticker=None, video=None, video_note=None, document=None,
        )
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}), \
             patch("pulse.ai_moderation._decode_media_frames", return_value=[object()]), \
             patch("pulse.ai_moderation._local_ocr_text", return_value="Guaranteed crypto profit https://example.invalid"):
            self.assertTrue(await image_contains_profanity(FakeBot(), message, spam_only=True))

    async def test_visual_sexual_media_is_detected_in_first_message_spam_path(self):
        class FakeTelegramFile:
            async def download_as_bytearray(self):
                return bytearray(b"image-bytes")

        class FakeBot:
            async def get_file(self, file_id):
                return FakeTelegramFile()

        class FakeClient:
            class moderations:
                @staticmethod
                async def create(**kwargs):
                    self.assertion_input = kwargs
                    result = SimpleNamespace(
                        categories=SimpleNamespace(sexual=True),
                        category_scores=SimpleNamespace(sexual=0.93),
                    )
                    return SimpleNamespace(results=[result])

        message = SimpleNamespace(
            caption="", photo=[SimpleNamespace(file_id="first-photo-id")],
            animation=None, sticker=None, video=None, video_note=None, document=None,
        )
        frame = Image.new("RGB", (16, 16), "white")
        fake_client = FakeClient()
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "test-key", "PULSE_IMAGE_SEXUAL_THRESHOLD": "0.80"}),
            patch("pulse.ai_moderation._decode_media_frames", return_value=[frame]),
            patch("pulse.ai_moderation._local_ocr_text", return_value="ordinary image text"),
            patch("pulse.ai_moderation._get_client", return_value=fake_client),
        ):
            self.assertTrue(await image_contains_profanity(FakeBot(), message, spam_only=True))

    async def test_ordinary_text_inside_photo_is_not_spam(self):
        class FakeTelegramFile:
            async def download_as_bytearray(self):
                return bytearray(b"image-bytes")

        class FakeBot:
            async def get_file(self, file_id):
                return FakeTelegramFile()

        message = SimpleNamespace(
            caption="", photo=[SimpleNamespace(file_id="photo-id")],
            animation=None, sticker=None, video=None, video_note=None, document=None,
        )
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}), \
             patch("pulse.ai_moderation._decode_media_frames", return_value=[object()]), \
             patch("pulse.ai_moderation._local_ocr_text", return_value="A normal family photo"):
            self.assertFalse(await image_contains_profanity(FakeBot(), message, spam_only=True))


class MediaDecodeFastPathTests(unittest.TestCase):
    def test_still_image_decodes_to_rgb_frame(self):
        source = Image.new("RGB", (64, 48), "white")
        buffer = io.BytesIO()
        source.save(buffer, format="PNG")

        frames = _decode_media_frames(buffer.getvalue(), video_payload=False)

        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].mode, "RGB")
        self.assertEqual(frames[0].size, (64, 48))

    def test_animated_image_keeps_representative_frame_sampling(self):
        frames_in = [
            Image.new("RGB", (32, 32), color)
            for color in ("red", "green", "blue", "white", "black")
        ]
        buffer = io.BytesIO()
        frames_in[0].save(
            buffer,
            format="GIF",
            save_all=True,
            append_images=frames_in[1:],
            duration=100,
            loop=0,
        )

        frames = _decode_media_frames(buffer.getvalue(), video_payload=False)

        self.assertEqual(len(frames), 5)
        self.assertTrue(all(frame.mode == "RGB" for frame in frames))

    def test_even_frame_sampling_includes_first_and_last(self):
        self.assertEqual(_sample_frame_indexes(1), [0])
        self.assertEqual(_sample_frame_indexes(10), [0, 2, 4, 7, 9])

    def test_image_moderation_requires_sexual_flag_and_threshold(self):
        flagged = SimpleNamespace(categories=SimpleNamespace(sexual=True), category_scores=SimpleNamespace(sexual=0.91))
        below = SimpleNamespace(categories=SimpleNamespace(sexual=True), category_scores=SimpleNamespace(sexual=0.42))
        text_only = SimpleNamespace(categories=SimpleNamespace(sexual=False), category_scores=SimpleNamespace(sexual=0.99))
        self.assertTrue(_image_moderation_flagged(flagged, 0.80))
        self.assertFalse(_image_moderation_flagged(below, 0.80))
        self.assertFalse(_image_moderation_flagged(text_only, 0.80))


if __name__ == "__main__":
    unittest.main()
