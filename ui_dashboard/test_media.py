import sys
import types
import unittest
from unittest.mock import patch

from media import count_video_frames, open_video_frames


class OpenVideoFramesTests(unittest.TestCase):
    def test_opens_video_and_returns_metadata_and_frames(self):
        metadata = {"size": (2, 1), "fps": 24.0}
        frames = iter([metadata, b"rgb-frame"])
        fake_ffmpeg = types.SimpleNamespace(
            read_frames=lambda path, **kwargs: frames
        )

        with patch.dict(sys.modules, {"imageio_ffmpeg": fake_ffmpeg}):
            actual_metadata, actual_frames = open_video_frames("motion.h264")

        self.assertEqual(actual_metadata, metadata)
        self.assertEqual(next(actual_frames), b"rgb-frame")

    def test_reverse_decodes_back_from_selected_frame(self):
        frames = iter([{"size": (2, 1), "fps": 24.0}, b"rgb-frame"])
        read_frames = unittest.mock.Mock(return_value=frames)
        fake_ffmpeg = types.SimpleNamespace(read_frames=read_frames)

        with patch.dict(sys.modules, {"imageio_ffmpeg": fake_ffmpeg}):
            open_video_frames("motion.h264", frame_index=7, reverse=True)

        read_frames.assert_called_once_with(
            "motion.h264",
            pix_fmt="rgb24",
            output_params=["-vf", "trim=end_frame=8,reverse"],
        )

    def test_forward_decode_can_resume_at_selected_frame(self):
        frames = iter([{"size": (2, 1), "fps": 24.0}, b"rgb-frame"])
        read_frames = unittest.mock.Mock(return_value=frames)
        fake_ffmpeg = types.SimpleNamespace(read_frames=read_frames)

        with patch.dict(sys.modules, {"imageio_ffmpeg": fake_ffmpeg}):
            open_video_frames("motion.h264", frame_index=7)

        read_frames.assert_called_once_with(
            "motion.h264",
            pix_fmt="rgb24",
            output_params=["-vf", "trim=start_frame=7"],
        )

    def test_rejects_negative_frame_index(self):
        with self.assertRaisesRegex(ValueError, "cannot be negative"):
            open_video_frames("motion.h264", frame_index=-1)

    def test_counts_frames_from_video(self):
        fake_ffmpeg = types.SimpleNamespace(
            count_frames_and_secs=lambda path: (42, 1.5)
        )

        with patch.dict(sys.modules, {"imageio_ffmpeg": fake_ffmpeg}):
            self.assertEqual(count_video_frames("motion.h264"), 42)

    def test_missing_ffmpeg_package_has_install_instructions(self):
        with patch.dict(sys.modules, {"imageio_ffmpeg": None}):
            with self.assertRaisesRegex(
                RuntimeError, "pip install -r ui_dashboard/requirements.txt"
            ):
                open_video_frames("missing.h264")


if __name__ == "__main__":
    unittest.main()
