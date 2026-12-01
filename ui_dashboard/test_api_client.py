import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from api_client import AuthenticationError, ConnectionError, SecurityAppClient


class RecordingApiClientTests(unittest.TestCase):
    def setUp(self):
        self.client = SecurityAppClient("http://security-server", "test-key")

    def test_get_recordings_returns_server_metadata_with_auth(self):
        response = Mock(status_code=200)
        response.json.return_value = {
            "recordings": [
                {
                    "filename": "motion_latest.h264",
                    "size_bytes": 100,
                    "modified_at": "2026-11-26T12:00:00+00:00",
                    "url": "/recordings/motion_latest.h264",
                }
            ]
        }
        self.client.session.get = Mock(return_value=response)

        recordings = self.client.get_recordings()

        self.assertEqual(recordings[0]["filename"], "motion_latest.h264")
        self.client.session.get.assert_called_once_with(
            "http://security-server/recordings",
            headers={"X-API-KEY": "test-key"},
            timeout=self.client.timeout,
        )

    def test_get_recordings_surfaces_authentication_errors(self):
        self.client.session.get = Mock(return_value=Mock(status_code=401))

        with self.assertRaises(AuthenticationError):
            self.client.get_recordings()

    def test_download_recording_writes_content_and_uses_auth(self):
        response = Mock(status_code=200)
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.iter_content.return_value = [b"video-", b"data"]
        self.client.session.get = Mock(return_value=response)

        with tempfile.TemporaryDirectory() as temp_dir:
            destination = str(Path(temp_dir) / "motion_clip.h264")
            self.client.download_recording("motion_clip.h264", destination)

            self.assertEqual(Path(destination).read_bytes(), b"video-data")

        self.client.session.get.assert_called_once_with(
            "http://security-server/recordings/motion_clip.h264",
            headers={"X-API-KEY": "test-key"},
            stream=True,
            timeout=self.client.timeout,
        )

    def test_download_recording_rejects_non_recording_filename(self):
        self.client.session.get = Mock()

        with self.assertRaises(ValueError):
            self.client.download_recording("../private.txt", "unused")

        self.client.session.get.assert_not_called()

    def test_download_recording_surfaces_missing_recording(self):
        response = Mock(status_code=404)
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        self.client.session.get = Mock(return_value=response)

        with tempfile.TemporaryDirectory() as temp_dir:
            destination = str(Path(temp_dir) / "motion_missing.h264")
            with self.assertRaises(ConnectionError):
                self.client.download_recording("motion_missing.h264", destination)

    def test_delete_recording_uses_authenticated_delete_endpoint(self):
        response = Mock(status_code=200)
        response.json.return_value = {
            "deleted": True,
            "filename": "motion_clip.h264",
        }
        self.client.session.delete = Mock(return_value=response)

        result = self.client.delete_recording("motion_clip.h264")

        self.assertTrue(result["deleted"])
        self.client.session.delete.assert_called_once_with(
            "http://security-server/recordings/motion_clip.h264",
            headers={"X-API-KEY": "test-key"},
            timeout=self.client.timeout,
        )

    def test_delete_recording_rejects_invalid_filename(self):
        self.client.session.delete = Mock()

        with self.assertRaises(ValueError):
            self.client.delete_recording("../private.h264")

        self.client.session.delete.assert_not_called()

    def test_delete_recording_surfaces_authentication_and_active_recording_errors(self):
        self.client.session.delete = Mock(return_value=Mock(status_code=401))
        with self.assertRaises(AuthenticationError):
            self.client.delete_recording("motion_clip.h264")

        self.client.session.delete = Mock(return_value=Mock(status_code=409))
        with self.assertRaisesRegex(ConnectionError, "while it is active"):
            self.client.delete_recording("motion_clip.h264")


if __name__ == "__main__":
    unittest.main()
