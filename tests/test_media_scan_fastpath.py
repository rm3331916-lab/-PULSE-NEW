import io
import unittest

from PIL import Image

from types import SimpleNamespace

from pulse.ai_moderation import _decode_media_frames, _image_moderation_flagged, _sample_frame_indexes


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
