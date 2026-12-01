import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtGui import QCloseEvent
from PyQt5.QtWidgets import QApplication, QListWidgetItem, QMessageBox

from ui.main_window import APIWorker, RecordingsDialog
from PyQt5.QtCore import Qt


class RecordingsDialogPlaybackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.worker = APIWorker(Mock())
        with patch("threading.Thread.start"):
            self.dialog = RecordingsDialog(self.worker)
        self.dialog._on_recordings_updated([])

    def tearDown(self):
        self.dialog.close()

    @patch("ui.main_window.open_video_frames")
    def test_reverse_starts_before_current_frame(self, open_frames):
        self.dialog._current_video_path = "motion.h264"
        self.dialog._frame_iterator = iter([])
        self.dialog._frame_size = (1, 1)
        self.dialog._frame_index = 4
        self.dialog._frame_rate = 24.0
        self.dialog.frame_timer.start(1000)
        open_frames.return_value = (
            {"size": (1, 1), "fps": 24.0},
            iter([b"\x00\x00\x00"]),
        )

        self.dialog._toggle_direction()

        open_frames.assert_called_once_with(
            "motion.h264",
            frame_index=3,
            reverse=True,
        )
        self.assertEqual(self.dialog._frame_index, 3)
        self.assertEqual(self.dialog.reverse_button.text(), "Forward")
        self.assertTrue(self.dialog.frame_timer.isActive())

    def test_pause_and_fast_forward_controls(self):
        self.dialog._frame_iterator = iter([b"\x00\x00\x00"])
        self.dialog._frame_interval_ms = 40
        self.dialog.play_pause_button.setEnabled(True)
        self.dialog.fast_forward_button.setEnabled(True)
        self.dialog.frame_timer.start(40)

        self.dialog._toggle_playback()
        self.assertFalse(self.dialog.frame_timer.isActive())
        self.assertEqual(self.dialog.play_pause_button.text(), "Resume")

        self.dialog._toggle_playback()
        self.assertTrue(self.dialog.frame_timer.isActive())
        self.assertEqual(self.dialog.play_pause_button.text(), "Pause")

        self.dialog._toggle_speed()
        self.assertEqual(self.dialog.frame_timer.interval(), 20)
        self.assertEqual(self.dialog.fast_forward_button.text(), "Normal Speed")

    @patch("ui.main_window.open_video_frames")
    def test_timeline_shows_duration_and_seeks_to_selected_frame(self, open_frames):
        self.dialog._current_video_path = "motion.h264"
        self.dialog._frame_iterator = iter([])
        self.dialog._frame_size = (1, 1)
        self.dialog._frame_rate = 2.0
        self.dialog._frame_count = 10
        self.dialog._frame_index = 0
        self.dialog._set_recording_duration("motion.h264", 10)
        open_frames.return_value = (
            {"size": (1, 1), "fps": 2.0},
            iter([b"\x00\x00\x00"]),
        )

        self.dialog.seek_slider.setValue(6)

        open_frames.assert_called_once_with(
            "motion.h264",
            frame_index=6,
            reverse=False,
        )
        self.assertEqual(self.dialog._frame_index, 6)
        self.assertEqual(self.dialog.current_time_label.text(), "00:00:03")
        self.assertEqual(self.dialog.duration_label.text(), "00:00:05")
        self.assertEqual(self.dialog.seek_slider.maximum(), 9)

    @patch("ui.main_window.open_video_frames")
    def test_seek_uses_reverse_direction_when_reversing(self, open_frames):
        self.dialog._current_video_path = "motion.h264"
        self.dialog._frame_iterator = iter([])
        self.dialog._frame_size = (1, 1)
        self.dialog._frame_rate = 2.0
        self.dialog._frame_count = 10
        self.dialog._frame_index = 7
        self.dialog._playback_direction = -1
        self.dialog.seek_slider.setRange(0, 9)
        self.dialog.seek_slider.setEnabled(True)
        open_frames.return_value = (
            {"size": (1, 1), "fps": 2.0},
            iter([b"\x00\x00\x00"]),
        )

        self.dialog.seek_slider.setValue(3)

        open_frames.assert_called_once_with(
            "motion.h264",
            frame_index=3,
            reverse=True,
        )
        self.assertEqual(self.dialog._frame_index, 3)

    def test_playback_time_includes_hours_and_minutes(self):
        self.assertEqual(
            self.dialog._format_playback_time(3661.9),
            "01:01:01",
        )

    def test_delete_button_requires_selection_and_confirms_before_dispatch(self):
        self.assertFalse(self.dialog.delete_button.isEnabled())
        item = QListWidgetItem("motion_clip.h264")
        item.setData(Qt.UserRole, "motion_clip.h264")
        self.dialog.recording_list.addItem(item)
        self.dialog.recording_list.setCurrentItem(item)
        self.assertTrue(self.dialog.delete_button.isEnabled())

        with patch(
            "ui.main_window.QMessageBox.question",
            return_value=QMessageBox.No,
        ) as confirm, patch("threading.Thread.start") as start_thread:
            self.dialog._delete_selected()

        confirm.assert_called_once()
        start_thread.assert_not_called()
        self.assertTrue(self.dialog.delete_button.isEnabled())

    def test_confirmed_delete_runs_in_background(self):
        item = QListWidgetItem("motion_clip.h264")
        item.setData(Qt.UserRole, "motion_clip.h264")
        self.dialog.recording_list.addItem(item)
        self.dialog.recording_list.setCurrentItem(item)

        with patch(
            "ui.main_window.QMessageBox.question",
            return_value=QMessageBox.Yes,
        ), patch("threading.Thread") as thread:
            self.dialog._delete_selected()

        thread.assert_called_once()
        self.assertEqual(
            thread.call_args.kwargs["target"],
            self.worker.delete_recording,
        )
        self.assertEqual(thread.call_args.kwargs["args"], ("motion_clip.h264",))
        self.assertFalse(self.dialog.delete_button.isEnabled())

    def test_close_defers_temp_cleanup_until_frame_count_finishes(self):
        count_thread = Mock()
        count_thread.is_alive.return_value = True
        self.dialog._recording_count_threads.append(count_thread)
        self.dialog._temp_dir.cleanup()
        temp_dir = Mock()
        self.dialog._temp_dir = temp_dir
        started_threads = []

        with patch(
            "threading.Thread.start",
            new=lambda thread: started_threads.append(thread),
        ):
            event = QCloseEvent()
            self.dialog.closeEvent(event)

        self.assertTrue(event.isAccepted())
        temp_dir.cleanup.assert_not_called()
        cleanup_thread = started_threads[0]
        cleanup_thread._target(*cleanup_thread._args, **cleanup_thread._kwargs)

        count_thread.join.assert_called_once_with()
        temp_dir.cleanup.assert_called_once_with()
        count_thread.is_alive.return_value = False
