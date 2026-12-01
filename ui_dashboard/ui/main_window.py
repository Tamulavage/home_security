"""
Main window for the security dashboard application.
"""

import threading
import time
import io
import os
import tempfile
from datetime import datetime
from typing import Optional
from PyQt5.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QDialog, QLabel, QGroupBox, QMessageBox, QListWidget, QListWidgetItem,
    QSlider
)
from PyQt5.QtCore import Qt, QTimer, pyqtSignal, QObject
from PyQt5.QtGui import QFont, QImage, QPixmap

from config import Config
from api_client import (
    SecurityAppClient, ConnectionError, AuthenticationError, CameraDisabledError
)

from .widgets import (
    VideoStreamWidget, MotionIndicatorWidget, TemperatureHumidityWidget,
    StatusLabel, CameraControlButton, SettingsPanel
)
from .styles import MAIN_STYLESHEET
from media import count_video_frames, open_video_frames


class APIWorker(QObject):
    """Worker thread for API calls without blocking UI."""
    
    status_updated = pyqtSignal(dict)
    video_frame = pyqtSignal(bytes)
    error_occurred = pyqtSignal(str)
    connected = pyqtSignal(bool)
    recording_disabled = pyqtSignal(str)
    recording_control_finished = pyqtSignal()
    recordings_updated = pyqtSignal(list)
    recording_downloaded = pyqtSignal(str, str)
    recording_deleted = pyqtSignal(str)
    recordings_error = pyqtSignal(str)
    recording_duration_updated = pyqtSignal(str, int)
    recording_duration_error = pyqtSignal(str, str)
    
    def __init__(self, client: SecurityAppClient):
        super().__init__()
        self.client = client
        self.running = True
        self.video_streaming = False
    
    def poll_status(self):
        """Poll server status in a background thread."""
        while self.running:
            try:
                status = self.client.get_status()
                self.status_updated.emit(status)
                self.connected.emit(True)
            except (ConnectionError, AuthenticationError) as e:
                self.error_occurred.emit(str(e))
                self.connected.emit(False)
            except Exception as e:
                self.error_occurred.emit(f"Unexpected error: {str(e)}")
                self.connected.emit(False)
            
            time.sleep(2)  # Poll every 2 seconds
    
    def stream_video(self):
        """Stream video from server."""
        self.video_streaming = True
        frame_buffer = b""
        
        try:
            for chunk in self.client.get_video_stream():
                if not self.video_streaming or not self.running:
                    break
                
                frame_buffer += chunk
                
                # Look for JPEG frame boundaries
                if b"\xff\xd8" in frame_buffer and b"\xff\xd9" in frame_buffer:
                    start = frame_buffer.find(b"\xff\xd8")
                    end = frame_buffer.find(b"\xff\xd9", start) + 2
                    
                    if start != -1 and end > start:
                        frame_data = frame_buffer[start:end]
                        self.video_frame.emit(frame_data)
                        frame_buffer = frame_buffer[end:]
        
        except CameraDisabledError:
            self.error_occurred.emit("Camera is disabled on server")
            self.video_streaming = False
        except (ConnectionError, AuthenticationError) as e:
            self.error_occurred.emit(str(e))
            self.video_streaming = False
        except Exception as e:
            if self.video_streaming:  # Only report if we weren't trying to stop
                self.error_occurred.emit(f"Video stream error: {str(e)}")
            self.video_streaming = False

    def disable_recording(
        self,
        during_current_motion: bool = False,
    ):
        """Disable motion-triggered recordings without blocking the UI."""
        try:
            self.client.disable_recording(
                during_current_motion=during_current_motion,
            )
            if during_current_motion:
                message = "Recording suppressed for the current motion period"
            else:
                message = "Recording disabled until re-enabled"
            self.recording_disabled.emit(message)
        except Exception as e:
            self.error_occurred.emit(f"Recording control error: {e}")
        finally:
            self.recording_control_finished.emit()

    def enable_recording(self):
        """Re-enable motion-triggered recordings without blocking the UI."""
        try:
            self.client.enable_recording()
            self.recording_disabled.emit("Recording re-enabled")
        except Exception as e:
            self.error_occurred.emit(f"Recording control error: {e}")
        finally:
            self.recording_control_finished.emit()

    def load_recordings(self):
        """Load the server's saved motion recordings."""
        try:
            self.recordings_updated.emit(self.client.get_recordings())
        except Exception as e:
            self.recordings_error.emit(f"Failed to load recordings: {e}")

    def download_recording(self, filename: str, destination: str):
        """Download a saved recording without blocking the UI."""
        try:
            self.client.download_recording(filename, destination)
            self.recording_downloaded.emit(filename, destination)
        except Exception as e:
            self.recordings_error.emit(f"Failed to download recording: {e}")

    def delete_recording(self, filename: str):
        """Delete a saved recording without blocking the UI."""
        try:
            self.client.delete_recording(filename)
            self.recording_deleted.emit(filename)
        except Exception as e:
            self.recordings_error.emit(f"Failed to delete recording: {e}")

    def count_recording_frames(self, path: str):
        """Count frames without blocking the UI during playback."""
        try:
            self.recording_duration_updated.emit(path, count_video_frames(path))
        except Exception as e:
            self.recording_duration_error.emit(path, str(e))
    
    def stop(self):
        """Stop all operations."""
        self.running = False
        self.video_streaming = False


class RecordingsDialog(QDialog):
    """Browse and play saved motion recordings."""

    def __init__(self, worker: APIWorker, parent=None):
        super().__init__(parent)
        self.worker = worker
        self._busy = False
        self._downloading = False
        self._downloaded_files = {}
        self._frame_iterator = None
        self._frame_size = None
        self._frame_interval_ms = 40
        self._frame_index = -1
        self._frame_rate = 0.0
        self._frame_count = 0
        self._updating_seek_slider = False
        self._playback_direction = 1
        self._playback_speed = 1
        self._current_video_path = None
        self._recording_count_threads = []
        self._temp_dir = tempfile.TemporaryDirectory(
            prefix="security-dashboard-recordings-"
        )

        self.setWindowTitle("Recorded Videos")
        self.resize(1000, 620)

        layout = QVBoxLayout(self)
        content_layout = QHBoxLayout()
        self.recording_list = QListWidget()
        self.recording_list.currentItemChanged.connect(
            self._on_selection_changed
        )
        self.recording_list.itemDoubleClicked.connect(
            lambda _item: self._play_selected()
        )
        content_layout.addWidget(self.recording_list, 1)

        self.video_widget = QLabel("Select a recording to play")
        self.video_widget.setAlignment(Qt.AlignCenter)
        self.video_widget.setStyleSheet("background-color: black; color: white;")
        self.video_widget.setMinimumSize(640, 360)
        content_layout.addWidget(self.video_widget, 3)
        layout.addLayout(content_layout)

        seek_layout = QHBoxLayout()
        self.current_time_label = QLabel("00:00:00")
        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.setRange(0, 0)
        self.seek_slider.setEnabled(False)
        self.seek_slider.setTracking(False)
        self.seek_slider.setToolTip("Seek through the recording")
        self.duration_label = QLabel("00:00:00")
        seek_layout.addWidget(self.current_time_label)
        seek_layout.addWidget(self.seek_slider, 1)
        seek_layout.addWidget(self.duration_label)
        layout.addLayout(seek_layout)
        self.seek_slider.valueChanged.connect(self._on_seek_value_changed)
        self.seek_slider.sliderMoved.connect(self._preview_seek_position)
        self.seek_slider.sliderReleased.connect(self._seek_to_slider_position)

        controls_layout = QHBoxLayout()
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self._refresh_recordings)
        controls_layout.addWidget(self.refresh_button)

        self.delete_button = QPushButton("Delete Selected")
        self.delete_button.setEnabled(False)
        self.delete_button.clicked.connect(self._delete_selected)
        controls_layout.addWidget(self.delete_button)

        self.play_button = QPushButton("Play Selected")
        self.play_button.setEnabled(False)
        self.play_button.clicked.connect(self._play_selected)
        controls_layout.addWidget(self.play_button)

        self.play_pause_button = QPushButton("Pause")
        self.play_pause_button.setEnabled(False)
        self.play_pause_button.clicked.connect(self._toggle_playback)
        controls_layout.addWidget(self.play_pause_button)

        self.reverse_button = QPushButton("Reverse")
        self.reverse_button.setEnabled(False)
        self.reverse_button.clicked.connect(self._toggle_direction)
        controls_layout.addWidget(self.reverse_button)

        self.fast_forward_button = QPushButton("Fast Forward")
        self.fast_forward_button.setEnabled(False)
        self.fast_forward_button.clicked.connect(self._toggle_speed)
        controls_layout.addWidget(self.fast_forward_button)

        self.status_label = QLabel("Loading recordings...")
        controls_layout.addWidget(self.status_label, 1)
        layout.addLayout(controls_layout)

        self.frame_timer = QTimer(self)
        self.frame_timer.timeout.connect(self._display_next_frame)

        self.worker.recordings_updated.connect(self._on_recordings_updated)
        self.worker.recording_downloaded.connect(self._on_recording_downloaded)
        self.worker.recording_deleted.connect(self._on_recording_deleted)
        self.worker.recordings_error.connect(self._on_recordings_error)
        self.worker.recording_duration_updated.connect(
            self._on_recording_duration_updated
        )
        self.worker.recording_duration_error.connect(
            self._on_recording_duration_error
        )
        self._refresh_recordings()

    def _refresh_recordings(self):
        if self._busy:
            return
        self._busy = True
        self.refresh_button.setEnabled(False)
        self._update_selection_buttons()
        self.status_label.setText("Loading recordings...")
        threading.Thread(
            target=self.worker.load_recordings,
            daemon=True,
        ).start()

    def _on_recordings_updated(self, recordings):
        self._busy = False
        self.refresh_button.setEnabled(True)
        self.recording_list.clear()
        for recording in recordings:
            filename = recording["filename"]
            item = QListWidgetItem(
                "{}\n{}".format(filename, recording.get("modified_at", ""))
            )
            item.setData(Qt.UserRole, filename)
            self.recording_list.addItem(item)

        if recordings:
            self.status_label.setText(
                "{} recording(s) available".format(len(recordings))
            )
        else:
            self.status_label.setText("No saved recordings")
        self._update_selection_buttons()

    def _on_selection_changed(self, current, _previous):
        self._update_selection_buttons()

    def _update_selection_buttons(self):
        has_selection = self.recording_list.currentItem() is not None
        self.play_button.setEnabled(has_selection and not self._busy)
        self.delete_button.setEnabled(has_selection and not self._busy)

    def _delete_selected(self):
        if self._busy:
            return
        item = self.recording_list.currentItem()
        if item is None:
            return

        filename = item.data(Qt.UserRole)
        confirmation = QMessageBox.question(
            self,
            "Delete Recording",
            "Delete {}?".format(filename),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if confirmation != QMessageBox.Yes:
            return

        self._busy = True
        self.refresh_button.setEnabled(False)
        self._update_selection_buttons()
        self.status_label.setText("Deleting {}...".format(filename))
        threading.Thread(
            target=self.worker.delete_recording,
            args=(filename,),
            daemon=True,
        ).start()

    def _on_recording_deleted(self, filename):
        self._busy = False
        cached_path = self._downloaded_files.pop(filename, None)
        if cached_path and self._current_video_path == cached_path:
            self._stop_playback()
            self._reset_timeline()
            self.video_widget.setText("Select a recording to play")
        self._refresh_recordings()

    def _play_selected(self):
        if self._busy:
            return
        item = self.recording_list.currentItem()
        if item is None:
            return

        filename = item.data(Qt.UserRole)
        cached_path = self._downloaded_files.get(filename)
        if cached_path and os.path.isfile(cached_path):
            self._play_file(cached_path)
            return

        download_path = os.path.join(self._temp_dir.name, filename)
        self._busy = True
        self._downloading = True
        self.refresh_button.setEnabled(False)
        self.play_button.setEnabled(False)
        self.status_label.setText("Downloading {}...".format(filename))
        threading.Thread(
            target=self.worker.download_recording,
            args=(filename, download_path),
            daemon=True,
        ).start()

    def _on_recording_downloaded(self, filename, path):
        self._busy = False
        self._downloading = False
        self.refresh_button.setEnabled(True)
        self._update_selection_buttons()
        self._downloaded_files[filename] = path
        self._play_file(path)

    def _play_file(self, path):
        self._stop_playback()
        self._reset_timeline()
        try:
            metadata, frames = open_video_frames(path)
            width, height = metadata["size"]
            fps = float(metadata["fps"])
            if width <= 0 or height <= 0 or fps <= 0:
                raise RuntimeError("The recording has invalid video metadata.")

            self._frame_iterator = frames
            self._frame_size = (width, height)
            self._frame_interval_ms = max(1, int(1000 / fps))
            self._frame_rate = fps
            self._frame_index = -1
            self._current_video_path = path
            duration = float(metadata.get("duration", 0) or 0)
            if duration > 0:
                self._set_recording_duration(
                    path,
                    max(1, int(round(duration * fps))),
                )
            if not self._display_next_frame():
                return
            self.frame_timer.start(self._playback_interval())
        except Exception as error:
            self._stop_playback()
            self.video_widget.setText("Unable to decode this recording")
            self.status_label.setText("Playback error: {}".format(error))
            return

        self.play_pause_button.setEnabled(True)
        self.reverse_button.setEnabled(True)
        self.fast_forward_button.setEnabled(True)
        self.status_label.setText("Playing {}".format(os.path.basename(path)))
        if self._frame_count == 0:
            count_thread = threading.Thread(
                target=self.worker.count_recording_frames,
                args=(path,),
                daemon=True,
            )
            self._recording_count_threads.append(count_thread)
            count_thread.start()

    def _toggle_playback(self):
        if self.frame_timer.isActive():
            self.frame_timer.stop()
            self.play_pause_button.setText("Resume")
        else:
            if self._frame_iterator is not None:
                self.frame_timer.start(self._playback_interval())
                self.play_pause_button.setText("Pause")

    def _toggle_direction(self):
        if self._current_video_path is None or self._frame_index < 0:
            return

        new_direction = -self._playback_direction
        next_frame_index = self._frame_index + new_direction
        if next_frame_index < 0:
            self.status_label.setText("Already at the beginning of the recording")
            return

        was_playing = self.frame_timer.isActive()
        self.frame_timer.stop()
        try:
            if self._frame_iterator is not None:
                close = getattr(self._frame_iterator, "close", None)
                if close is not None:
                    close()

            metadata, frames = open_video_frames(
                self._current_video_path,
                frame_index=next_frame_index,
                reverse=new_direction < 0,
            )
            width, height = metadata["size"]
            self._frame_iterator = frames
            self._frame_size = (width, height)
            self._playback_direction = new_direction
            if self._display_next_frame() and was_playing:
                self.frame_timer.start(self._playback_interval())
        except Exception as error:
            self._stop_playback()
            self.video_widget.setText("Unable to decode this recording")
            self.status_label.setText("Playback error: {}".format(error))

        self.reverse_button.setText(
            "Forward" if self._playback_direction < 0 else "Reverse"
        )

    def _toggle_speed(self):
        self._playback_speed = 1 if self._playback_speed == 2 else 2
        self.fast_forward_button.setText(
            "Normal Speed" if self._playback_speed == 2 else "Fast Forward"
        )
        if self.frame_timer.isActive():
            self.frame_timer.start(self._playback_interval())

    def _playback_interval(self):
        return max(1, int(self._frame_interval_ms / self._playback_speed))

    @staticmethod
    def _format_playback_time(seconds):
        total_seconds = max(0, int(seconds))
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return "{:02d}:{:02d}:{:02d}".format(hours, minutes, seconds)

    def _reset_timeline(self):
        self._frame_count = 0
        self.seek_slider.setEnabled(False)
        self._updating_seek_slider = True
        self.seek_slider.setRange(0, 0)
        self.seek_slider.setValue(0)
        self._updating_seek_slider = False
        self.current_time_label.setText("00:00:00")
        self.duration_label.setText("00:00:00")

    def _set_recording_duration(self, path, frame_count):
        if path != self._current_video_path or frame_count <= 0:
            return

        self._frame_count = frame_count
        duration = frame_count / self._frame_rate
        self._updating_seek_slider = True
        self.seek_slider.setRange(0, frame_count - 1)
        self.seek_slider.setValue(max(0, self._frame_index))
        self._updating_seek_slider = False
        self.seek_slider.setEnabled(frame_count > 1)
        self.duration_label.setText(self._format_playback_time(duration))

    def _on_recording_duration_updated(self, path, frame_count):
        self._set_recording_duration(path, frame_count)

    def _on_recording_duration_error(self, path, error):
        if path == self._current_video_path:
            self.status_label.setText(
                "Unable to determine video duration: {}".format(error)
            )

    def _on_seek_value_changed(self, frame_index):
        self._preview_seek_position(frame_index)
        if self._updating_seek_slider or self.seek_slider.isSliderDown():
            return
        self._seek_to_frame(frame_index)

    def _preview_seek_position(self, frame_index):
        if self._frame_rate > 0:
            self.current_time_label.setText(
                self._format_playback_time(frame_index / self._frame_rate)
            )

    def _seek_to_slider_position(self):
        self._seek_to_frame(self.seek_slider.value())

    def _seek_to_frame(self, frame_index):
        if (
            self._current_video_path is None
            or self._frame_iterator is None
            or self._frame_count <= 0
        ):
            return

        frame_index = min(max(0, frame_index), self._frame_count - 1)
        if frame_index == self._frame_index:
            return

        was_playing = self.frame_timer.isActive()
        self.frame_timer.stop()
        try:
            if self._frame_iterator is not None:
                close = getattr(self._frame_iterator, "close", None)
                if close is not None:
                    close()

            metadata, frames = open_video_frames(
                self._current_video_path,
                frame_index=frame_index,
                reverse=self._playback_direction < 0,
            )
            self._frame_iterator = frames
            self._frame_size = metadata["size"]
            self._frame_index = frame_index - self._playback_direction
            if self._display_next_frame() and was_playing:
                self.frame_timer.start(self._playback_interval())
        except Exception as error:
            self._stop_playback()
            self.video_widget.setText("Unable to decode this recording")
            self.status_label.setText("Playback error: {}".format(error))

    def _display_next_frame(self):
        if self._frame_iterator is None:
            return False

        try:
            frame = next(self._frame_iterator)
            self._frame_index += self._playback_direction
            width, height = self._frame_size
            if len(frame) != width * height * 3:
                raise RuntimeError("FFmpeg returned an incomplete video frame.")
        except StopIteration:
            reached_start = self._playback_direction < 0
            self._stop_playback()
            self.play_pause_button.setEnabled(False)
            self.play_pause_button.setText("Play")
            self.status_label.setText(
                "Playback reached the beginning"
                if reached_start else "Playback complete"
            )
            return False
        except Exception as error:
            self._stop_playback()
            self.play_pause_button.setEnabled(False)
            self.video_widget.setText("Unable to decode this recording")
            self.status_label.setText("Playback error: {}".format(error))
            return False

        image = QImage(
            frame,
            width,
            height,
            width * 3,
            QImage.Format_RGB888,
        ).copy()
        self._updating_seek_slider = True
        if self._frame_count > 0:
            self.seek_slider.setValue(
                min(max(0, self._frame_index), self._frame_count - 1)
            )
        self.current_time_label.setText(
            self._format_playback_time(self._frame_index / self._frame_rate)
        )
        self._updating_seek_slider = False
        pixmap = QPixmap.fromImage(image)
        self.video_widget.setPixmap(pixmap.scaled(
            self.video_widget.size(),
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        ))
        return True

    def _stop_playback(self):
        self.frame_timer.stop()
        if self._frame_iterator is not None:
            close = getattr(self._frame_iterator, "close", None)
            if close is not None:
                close()
        self._frame_iterator = None
        self._frame_size = None
        self._frame_index = -1
        self._frame_rate = 0.0
        self._playback_direction = 1
        self._playback_speed = 1
        self._current_video_path = None
        self.play_pause_button.setText("Pause")
        self.reverse_button.setText("Reverse")
        self.fast_forward_button.setText("Fast Forward")
        self.play_pause_button.setEnabled(False)
        self.reverse_button.setEnabled(False)
        self.fast_forward_button.setEnabled(False)
        self.seek_slider.setEnabled(False)

    def _on_recordings_error(self, message):
        self._busy = False
        self._downloading = False
        self.refresh_button.setEnabled(True)
        self._update_selection_buttons()
        self.status_label.setText(message)

    @staticmethod
    def _cleanup_temp_dir_after_threads(temp_dir, threads):
        for thread in threads:
            thread.join()
        temp_dir.cleanup()

    def closeEvent(self, event):
        if self._downloading:
            self.status_label.setText("Wait for the recording download to finish.")
            event.ignore()
            return

        self._stop_playback()
        active_threads = [
            thread
            for thread in self._recording_count_threads
            if thread.is_alive()
        ]
        if active_threads:
            threading.Thread(
                target=self._cleanup_temp_dir_after_threads,
                args=(self._temp_dir, active_threads),
                daemon=True,
            ).start()
        else:
            self._temp_dir.cleanup()
        event.accept()


class MainWindow(QMainWindow):
    """Main dashboard window."""
    
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Security Dashboard")
        self.setGeometry(100, 100, 1000, 800)
        self.setStyleSheet(MAIN_STYLESHEET)
        
        # API client
        self.client: Optional[SecurityAppClient] = None
        self.worker: Optional[APIWorker] = None
        self.status_thread: Optional[threading.Thread] = None
        self.video_thread: Optional[threading.Thread] = None
        self.recording_disabled = False
        
        # UI components
        self._init_ui()
        
        # Timer for periodic updates
        self.update_timer = QTimer()
        self.update_timer.timeout.connect(self._on_timer_tick)
        self.update_timer.start(1000)  # 1 second timer for time display
        
        # Initialize or prompt for configuration
        self._init_client()
    
    def _init_ui(self):
        """Initialize UI components."""
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        
        main_layout = QVBoxLayout()
        main_layout.setSpacing(10)
        main_layout.setContentsMargins(10, 10, 10, 10)
        
        # Video display
        self.video_widget = VideoStreamWidget()
        main_layout.addWidget(self.video_widget)
        
        # Camera control buttons
        button_layout = QHBoxLayout()
        
        self.camera_button = CameraControlButton()
        self.camera_button.clicked.connect(self._on_camera_button_clicked)
        button_layout.addWidget(self.camera_button)
        
        settings_button = QPushButton("Settings")
        settings_button.clicked.connect(self._on_settings_clicked)
        button_layout.addWidget(settings_button)
        
        refresh_button = QPushButton("Refresh")
        refresh_button.clicked.connect(self._on_refresh_clicked)
        button_layout.addWidget(refresh_button)

        recordings_button = QPushButton("Recorded Videos")
        recordings_button.clicked.connect(self._on_recordings_clicked)
        button_layout.addWidget(recordings_button)

        self.pause_recording_button = QPushButton("Not actively recording")
        self.pause_recording_button.setObjectName("successButton")
        self.pause_recording_button.clicked.connect(
            self._on_pause_recording_clicked
        )
        button_layout.addWidget(self.pause_recording_button)
        
        button_layout.addStretch()
        main_layout.addLayout(button_layout)
        
        # Status group
        status_group = QGroupBox("Status")
        status_layout = QVBoxLayout()
        
        self.status_label = StatusLabel()
        status_layout.addWidget(self.status_label)
        
        self.motion_indicator = MotionIndicatorWidget()
        status_layout.addWidget(self.motion_indicator)
        
        self.temp_humidity = TemperatureHumidityWidget()
        status_layout.addWidget(self.temp_humidity)
        
        status_group.setLayout(status_layout)
        main_layout.addWidget(status_group)
        
        central_widget.setLayout(main_layout)
        
        # Status bar
        self.statusBar().showMessage("Initializing...")
    
    def _init_client(self):
        """Initialize API client or prompt for configuration."""
        config = Config.load()
        server_url = config.get("server_url", "")
        api_key = config.get("api_key", "")
        
        if server_url and api_key:
            self._create_client(server_url, api_key)
        else:
            self._show_settings_dialog()
    
    def _create_client(self, server_url: str, api_key: str):
        """Create API client and start background threads."""
        try:
            # Validate connection first
            test_client = SecurityAppClient(server_url, api_key)
            if not test_client.validate_connection():
                QMessageBox.warning(
                    self, "Connection Failed",
                    "Unable to connect to server. Please check the server URL and API key."
                )
                self._show_settings_dialog()
                return
            
            # Create actual client
            self.client = SecurityAppClient(server_url, api_key)
            
            # Save configuration
            Config.save(server_url, api_key)
            
            # Create worker
            self.worker = APIWorker(self.client)
            self.worker.status_updated.connect(self._on_status_updated)
            self.worker.video_frame.connect(self._on_video_frame)
            self.worker.error_occurred.connect(self._on_error)
            self.worker.connected.connect(self._on_connected)
            self.worker.recording_disabled.connect(
                self.statusBar().showMessage
            )
            self.worker.recording_control_finished.connect(
                lambda: self.pause_recording_button.setEnabled(True)
            )
            
            # Start status polling thread
            self.status_thread = threading.Thread(
                target=self.worker.poll_status,
                daemon=True
            )
            self.status_thread.start()
            
            # Start video streaming
            self.video_thread = threading.Thread(
                target=self.worker.stream_video,
                daemon=True
            )
            self.video_thread.start()
            
            self.status_label.set_status("connecting")
            self.statusBar().showMessage("Connected to server")
            
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to initialize client: {str(e)}")
            self._show_settings_dialog()
    
    def _show_settings_dialog(self):
        """Show settings dialog for configuration."""
        dialog = QDialog(self)
        dialog.setWindowTitle("Server Configuration")
        dialog.setGeometry(200, 200, 400, 200)
        
        layout = QVBoxLayout()
        
        # Settings panel
        self.settings_panel = SettingsPanel()
        
        # Load existing settings
        config = Config.load()
        self.settings_panel.set_server_url(config.get("server_url", ""))
        self.settings_panel.set_api_key(config.get("api_key", ""))
        
        layout.addWidget(self.settings_panel)
        
        # Save button
        save_button = QPushButton("Connect & Save")
        save_button.clicked.connect(
            lambda: self._on_settings_save(dialog)
        )
        layout.addWidget(save_button)
        
        dialog.setLayout(layout)
        dialog.exec_()
    
    def _on_settings_clicked(self):
        """Handle settings button click."""
        self._show_settings_dialog()
    
    def _on_settings_save(self, dialog: QDialog):
        """Handle settings save."""
        server_url = self.settings_panel.get_server_url().strip()
        api_key = self.settings_panel.get_api_key().strip()
        
        if not server_url or not api_key:
            QMessageBox.warning(self, "Validation Error", "Server URL and API Key are required")
            return
        
        # Stop existing threads
        if self.worker:
            self.worker.stop()
        
        # Create new client with new settings
        self._create_client(server_url, api_key)
        dialog.close()
    
    def _on_camera_button_clicked(self):
        """Handle camera button click."""
        if not self.client:
            QMessageBox.warning(self, "Error", "Not connected to server")
            return
        
        self.camera_button.set_loading(True)
        
        def toggle_camera():
            try:
                if self.client.camera_enabled:
                    self.client.stop_camera()
                else:
                    self.client.start_camera()
                    self.worker.video_streaming = True
                    if not self.video_thread.is_alive():
                        self.video_thread = threading.Thread(
                            target=self.worker.stream_video,
                            daemon=True
                        )
                        self.video_thread.start()

                # Refresh status
                status = self.client.get_status()
                self.status_updated_emit = pyqtSignal(dict)
                self._on_status_updated(status)
            except Exception as e:
                self._on_error(f"Camera control error: {str(e)}")
            finally:
                self.camera_button.set_loading(False)
        
        thread = threading.Thread(target=toggle_camera, daemon=True)
        thread.start()
    
    def _on_refresh_clicked(self):
        """Handle refresh button click."""
        if not self.client:
            return
        
        def refresh():
            try:
                status = self.client.get_status()
                self._on_status_updated(status)
            except Exception as e:
                self._on_error(str(e))
        
        thread = threading.Thread(target=refresh, daemon=True)
        thread.start()

    def _on_recordings_clicked(self):
        """Open the saved recordings browser."""
        if not self.worker:
            QMessageBox.warning(self, "Not Connected", "Not connected to server")
            return
        dialog = RecordingsDialog(self.worker, self)
        dialog.exec_()

    def _on_pause_recording_clicked(self):
        """Disable or re-enable motion-triggered recordings."""
        if not self.client or not self.worker:
            QMessageBox.warning(self, "Not Connected", "Not connected to server")
            return

        if self.recording_disabled:
            self._start_recording_enable()
            return

        choice = QMessageBox(self)
        choice.setWindowTitle("Disable Recording")
        choice.setText("Choose a recording disable option:")
        disable_button = choice.addButton("Disable Until Re-enabled", QMessageBox.AcceptRole)
        motion_button = choice.addButton(
            "Current Motion Period", QMessageBox.AcceptRole
        )
        choice.addButton("Cancel", QMessageBox.RejectRole)
        choice.exec_()

        if choice.clickedButton() == disable_button:
            self._start_recording_disable()
        elif choice.clickedButton() == motion_button:
            self._start_recording_disable(during_current_motion=True)

    def _start_recording_disable(self, during_current_motion: bool = False):
        """Run the recording control request in a background thread."""
        if not self.worker:
            return
        self.pause_recording_button.setEnabled(False)
        thread = threading.Thread(
            target=self.worker.disable_recording,
            kwargs={"during_current_motion": during_current_motion},
            daemon=True,
        )
        thread.start()

    def _start_recording_enable(self):
        """Run the recording enable request in a background thread."""
        if not self.worker:
            return
        self.pause_recording_button.setEnabled(False)
        thread = threading.Thread(
            target=self.worker.enable_recording,
            daemon=True,
        )
        thread.start()
    
    def _on_status_updated(self, status: dict):
        """Handle status update from worker."""
        self.motion_indicator.set_motion_detected(status.get("motion_detected", False))
        self.temp_humidity.update_data(
            status.get("temperature_f"),
            status.get("humidity")
        )
        self.camera_button.set_camera_state(status.get("camera_enabled", True))
        recording_active = status.get("recording_active", False)
        self.recording_disabled = status.get("recording_disabled", False)
        if self.recording_disabled:
            self.pause_recording_button.setText("Enable Recording")
            self.pause_recording_button.setObjectName("successButton")
        elif recording_active:
            self.pause_recording_button.setText("Disable Recording")
            self.pause_recording_button.setObjectName("dangerButton")
        else:
            self.pause_recording_button.setText("Disable Recording")
            self.pause_recording_button.setObjectName("successButton")
        self.pause_recording_button.style().unpolish(
            self.pause_recording_button
        )
        self.pause_recording_button.style().polish(
            self.pause_recording_button
        )
    
    def _on_video_frame(self, frame_data: bytes):
        """Handle video frame from worker."""
        self.video_widget.display_frame(frame_data)
    
    def _on_error(self, error_msg: str):
        """Handle error from worker."""
        self.statusBar().showMessage(f"Error: {error_msg}")
    
    def _on_connected(self, connected: bool):
        """Handle connection status change."""
        if connected:
            self.status_label.set_status("connected")
            self.motion_indicator.set_connected(True)
        else:
            self.status_label.set_status("disconnected")
            self.motion_indicator.set_connected(False)
            self.video_widget.clear_video()
    
    def _on_timer_tick(self):
        """Handle periodic timer tick."""
        now = datetime.now().strftime("%H:%M:%S")
        self.status_label.set_update_time(now)
    
    def closeEvent(self, event):
        """Handle window close event."""
        if self.worker:
            self.worker.stop()
        
        # Wait for threads to finish
        if self.status_thread:
            self.status_thread.join(timeout=2)
        if self.video_thread:
            self.video_thread.join(timeout=2)
        
        event.accept()
