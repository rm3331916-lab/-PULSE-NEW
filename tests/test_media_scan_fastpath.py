import io
import unittest

from PIL import Image

from pulse.ai_moderation import _decode_media_frames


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

        self.assertEqual(len(frames), 3)
        self.assertTrue(all(frame.mode == "RGB" for frame in frames))


if __name__ == "__main__":
    unittest.main()
