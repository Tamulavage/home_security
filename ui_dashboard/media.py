"""Helpers for decoding Pi camera recordings for desktop playback."""


def open_video_frames(
    path: str,
    *,
    frame_index: int = 0,
    reverse: bool = False,
):
    """Open a video with bundled FFmpeg and return its metadata and frames."""
    if frame_index < 0:
        raise ValueError("Frame index cannot be negative.")

    try:
        import imageio_ffmpeg
    except ImportError as error:
        raise RuntimeError(
            "The playback dependency is missing. Install it with "
            "`python -m pip install -r ui_dashboard/requirements.txt`."
        ) from error

    output_params = None
    if reverse:
        output_params = [
            "-vf",
            "trim=end_frame={},reverse".format(frame_index + 1),
        ]
    elif frame_index:
        output_params = ["-vf", "trim=start_frame={}".format(frame_index)]

    frames = imageio_ffmpeg.read_frames(
        path,
        pix_fmt="rgb24",
        output_params=output_params,
    )
    try:
        metadata = next(frames)
    except Exception:
        frames.close()
        raise
    return metadata, frames


def count_video_frames(path: str) -> int:
    """Count decoded video frames with bundled FFmpeg."""
    try:
        import imageio_ffmpeg
    except ImportError as error:
        raise RuntimeError(
            "The playback dependency is missing. Install it with "
            "`python -m pip install -r ui_dashboard/requirements.txt`."
        ) from error

    frame_count, _duration = imageio_ffmpeg.count_frames_and_secs(path)
    if frame_count <= 0:
        raise RuntimeError("The recording contains no video frames.")
    return frame_count
