import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from config import Config


class FakeSensorReader:
    pass


fake_sensors = types.ModuleType("sensors")
fake_sensors.SensorReader = FakeSensorReader
Config.API_KEY = "test-api-key"
with patch.dict(sys.modules, {"sensors": fake_sensors}):
    import app as server


class RecordingEndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.recordings_dir = Path(self.temp_dir.name)
        self.original_recordings_dir = Config.RECORDINGS_DIR
        self.original_active_recording_path = server.active_recording_path
        Config.RECORDINGS_DIR = self.recordings_dir
        self.client = server.app.test_client()
        self.auth_headers = {"X-API-KEY": "test-api-key"}

    def tearDown(self):
        Config.RECORDINGS_DIR = self.original_recordings_dir
        server.active_recording_path = self.original_active_recording_path
        self.temp_dir.cleanup()

    def test_list_returns_motion_recordings_newest_first(self):
        older = self.recordings_dir / "motion_older.h264"
        newer = self.recordings_dir / "motion_newer.h264"
        unrelated = self.recordings_dir / "other.h264"
        older.write_bytes(b"older")
        newer.write_bytes(b"newer-content")
        unrelated.write_bytes(b"not a motion recording")
        os.utime(older, (100, 100))
        os.utime(newer, (200, 200))

        response = self.client.get("/recordings", headers=self.auth_headers)

        self.assertEqual(response.status_code, 200)
        recordings = response.get_json()["recordings"]
        self.assertEqual(
            [recording["filename"] for recording in recordings],
            ["motion_newer.h264", "motion_older.h264"],
        )
        self.assertEqual(recordings[0]["size_bytes"], len(b"newer-content"))
        self.assertEqual(recordings[0]["url"], "/recordings/motion_newer.h264")
        self.assertEqual(recordings[0]["modified_at"], "1970-01-01T00:03:20+00:00")

    def test_recording_is_served_with_video_content_type(self):
        (self.recordings_dir / "motion_saved.h264").write_bytes(b"video-data")

        response = self.client.get(
            "/recordings/motion_saved.h264",
            headers=self.auth_headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "video/h264")
        self.assertEqual(response.data, b"video-data")
        response.close()

    def test_recording_endpoints_require_authentication(self):
        listing = self.client.get("/recordings")
        video = self.client.get("/recordings/motion_saved.h264")
        deletion = self.client.delete("/recordings/motion_saved.h264")

        self.assertEqual(listing.status_code, 401)
        self.assertEqual(video.status_code, 401)
        self.assertEqual(deletion.status_code, 401)

    def test_recording_route_does_not_serve_other_files(self):
        (self.recordings_dir / "private.txt").write_text("private", encoding="utf-8")

        response = self.client.get(
            "/recordings/private.txt",
            headers=self.auth_headers,
        )

        self.assertEqual(response.status_code, 404)

    def test_delete_removes_saved_recording(self):
        recording = self.recordings_dir / "motion_saved.h264"
        recording.write_bytes(b"video-data")

        response = self.client.delete(
            "/recordings/motion_saved.h264",
            headers=self.auth_headers,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {"deleted": True, "filename": "motion_saved.h264"},
        )
        self.assertFalse(recording.exists())

    def test_delete_rejects_non_recording_and_missing_files(self):
        (self.recordings_dir / "private.txt").write_text(
            "private", encoding="utf-8"
        )

        private_file = self.client.delete(
            "/recordings/private.txt",
            headers=self.auth_headers,
        )
        missing_recording = self.client.delete(
            "/recordings/motion_missing.h264",
            headers=self.auth_headers,
        )

        self.assertEqual(private_file.status_code, 404)
        self.assertEqual(missing_recording.status_code, 404)
        self.assertTrue((self.recordings_dir / "private.txt").exists())

    def test_delete_rejects_active_recording(self):
        recording = self.recordings_dir / "motion_active.h264"
        recording.write_bytes(b"video-data")
        server.active_recording_path = recording

        response = self.client.delete(
            "/recordings/motion_active.h264",
            headers=self.auth_headers,
        )

        self.assertEqual(response.status_code, 409)
        self.assertTrue(recording.exists())


if __name__ == "__main__":
    unittest.main()
