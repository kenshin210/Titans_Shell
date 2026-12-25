from pathlib import Path

try:
    import cv2
except Exception:  # OpenCV is optional (missing or broken install): without it the background stays static.
    cv2 = None
from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtGui import QImage, QPixmap

from Application.core import modules
from Application.core.config import DEFAULT_VIDEO_PATH
from Application.styles import load_stylesheet
from Application.ui.Settings.DebugLogging import log_error, log_info, log_warning


class VideoBackground(QObject):
    """Plays the background video behind the shell's pages."""

    def __init__(self, shell):
        """Prepare for the given shell window; init_video_background starts the video."""
        super().__init__(shell)
        self.shell = shell
        self.cap = None
        self.background_video_active = False

    def stop(self):
        """Stop the frame timer and close the video file."""
        if hasattr(self, "video_timer"):
            self.video_timer.stop()
        if self.cap:
            self.cap.release()
            self.cap = None

    def init_video_background(self):
        """Open the configured background video with OpenCV and start the frame timer, falling back to a static background on failure."""
        if hasattr(self, 'video_timer') and self.video_timer.isActive():
            self.video_timer.stop()
        if self.cap:
            self.cap.release()
        self.background_video_active = False

        video_path = Path(self.shell.config.get("_background_path", str(DEFAULT_VIDEO_PATH)))
        if not modules.is_active(self.shell.config, "background_video") or cv2 is None:
            if cv2 is None and modules.is_enabled(self.shell.config, "background_video"):
                log_warning("OpenCV is not installed; the background video is off.")
            self.shell.bg_label.clear()
        elif video_path.exists():
            self.cap = cv2.VideoCapture(str(video_path))
            if self.cap.isOpened():
                self.background_video_active = True
                log_info(f"Background video opened successfully: {video_path}")
                self.video_timer = QTimer(self.shell)
                self.video_timer.timeout.connect(self.update_video_frame)
                self.video_timer.start(33)
            else:
                log_error(f"Failed to open background video file (codec or format error): {video_path}")
        else:
            log_warning(f"Background video file not found at: {video_path}")
        self.update_content_background()

    def update_content_background(self):
        """Use a translucent content overlay while the background video plays, or a solid colour otherwise."""
        if not hasattr(self.shell, "content_widget"):
            return
        background_color = (
            "rgba(20, 20, 20, 160)"
            if self.background_video_active else "#141414"
        )
        self.shell.content_widget.setStyleSheet(
            load_stylesheet(
                theme_color=self.shell.get_theme_color(),
                border_radius=self.shell.get_border_radius(),
                background_color=background_color,
            )
        )
        self.shell.content_widget.update()

    def update_video_frame(self):
        """Read the next video frame, loop at the end, and paint it as the scaled background image."""
        if cv2 is not None and self.cap and self.cap.isOpened():
            ret, frame = self.cap.read()
            if not ret:
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ret, frame = self.cap.read()
            if ret:
                if not self.background_video_active:
                    self.background_video_active = True
                    self.update_content_background()
                if self.shell.width() > 0 and self.shell.height() > 0:
                    frame = cv2.resize(frame, (self.shell.width(), self.shell.height()))

                frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                h, w, ch = frame.shape
                qt_image = QImage(frame.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
                self.shell.bg_label.setPixmap(QPixmap.fromImage(qt_image))
            elif self.background_video_active:
                self.background_video_active = False
                self.update_content_background()
