"""Screen recording with gpu-screen-recorder, controlled from Quick Settings."""

import os
import shutil
import signal
import time
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QProcess, QStandardPaths, QTimer, pyqtSignal

from Application.core.notification_system import notify
from Application.ui.Settings.DebugLogging import log_error, log_info, log_warning

PROGRAM = "gpu-screen-recorder"
MIN_FREE_START_GB = 2
MIN_FREE_RUNNING_GB = 1
STOP_TIMEOUT_MS = 8000


def recordings_folder():
    """Folder the recordings are saved in (inside the user's Videos folder)."""
    videos = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MoviesLocation)
    return Path(videos or Path.home() / "Videos") / "Titans Recordings"


def _free_gb(folder):
    return shutil.disk_usage(folder).free / 1e9


def capture_target(screen_name):
    """The monitor Titans is on when the kernel knows it by that name, otherwise the first one."""
    if screen_name and "/" not in screen_name and any(Path("/sys/class/drm").glob(f"card*-{screen_name}")):
        return screen_name
    return "screen"


class ScreenRecorder(QObject):
    """One recording at a time; it continues while apps are open."""

    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = None
        self.path = None
        self.message = ""
        self.stopping = False
        self._output = ""
        self._started = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

    @property
    def recording(self):
        """True from the start of a recording until its file is complete."""
        return self.process is not None

    def elapsed_text(self):
        """Length of the running recording, such as 1:05 or 1:02:03."""
        seconds = int(time.monotonic() - self._started)
        hours, minutes = seconds // 3600, seconds // 60 % 60
        return f"{hours}:{minutes:02}:{seconds % 60:02}" if hours else f"{minutes}:{seconds % 60:02}"

    def start(self, screen_name=""):
        """Record the screen with the sound that is playing."""
        if self.process is not None:
            return
        program = shutil.which(PROGRAM)
        if program is None:
            self._fail(f"{PROGRAM} is not installed.")
            return
        folder = recordings_folder()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            free = _free_gb(folder)
        except OSError as error:
            self._fail(f"The recordings folder cannot be used: {error}")
            return
        if free < MIN_FREE_START_GB:
            self._fail(f"Only {free:.1f} GB of disk space is free; {MIN_FREE_START_GB} GB is needed.")
            return
        self.path = folder / f"Titans {datetime.now():%Y-%m-%d %H-%M-%S}.mp4"
        self.message, self._output, self.stopping = "", "", False
        self._started = time.monotonic()
        process = QProcess(self)
        self.process = process
        process.setStandardInputFile(QProcess.nullDevice())
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self._read)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._error)
        process.start(program, [
            "-w", capture_target(screen_name), "-f", "60", "-a", "default_output", "-ac", "aac",
            "-fallback-cpu-encoding", "yes", "-v", "no", "-o", str(self.path),
        ])
        self._timer.start()
        log_info("Screen recording started.")
        self.changed.emit()

    def stop(self):
        """Ask the recorder to finish and save the file."""
        if self.process is None or self.stopping:
            return
        self.stopping = True
        pid = self.process.processId()
        if pid:
            try:
                # SIGINT makes the recorder complete the file; terminate() would be SIGTERM.
                os.kill(pid, signal.SIGINT)
            except ProcessLookupError:
                pass
        self.changed.emit()

    def shutdown(self):
        """Save a running recording before Titans closes."""
        process = self.process
        if process is None:
            return
        self.stop()
        if not process.waitForFinished(STOP_TIMEOUT_MS) and self.process is not None:
            log_warning("The screen recorder did not stop in time and was ended.")
            process.kill()
            process.waitForFinished(1000)

    def _tick(self):
        """Update the time shown and stop before the disk is full."""
        try:
            if not self.stopping and _free_gb(self.path.parent) < MIN_FREE_RUNNING_GB:
                log_warning("Screen recording stopped: the disk is almost full.")
                self.stop()
        except OSError:
            pass
        self.changed.emit()

    def _read(self):
        text = bytes(self.process.readAllStandardOutput()).decode("utf-8", "replace")
        self._output = (self._output + text)[-4000:]

    def _finished(self, _exit_code, _exit_status):
        self._read()
        self._release()
        try:
            saved = self.path.stat().st_size > 0
        except OSError:
            saved = False
        if not saved:
            lines = [line.strip() for line in self._output.splitlines() if line.strip()]
            errors = [line for line in lines if "error" in line.lower()] or lines
            self._fail(errors[-1] if errors else "The recorder stopped without a message.")
            return
        self.message = f"Saved: {self.path.name}" if self.stopping else f"Stopped early: {self.path.name}"
        log_info(f"Screen recording ended: {self.path}")
        self._notify("Screen recording saved" if self.stopping else "Screen recording stopped early", str(self.path))
        self.changed.emit()

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            reason = self.process.errorString()
            self._release()
            self._fail(reason)

    def _release(self):
        self._timer.stop()
        self.process.deleteLater()
        self.process = None

    def _fail(self, reason):
        self.message = f"Could not record: {reason}"
        log_error(f"Screen recording failed: {reason}")
        self._notify("Screen recording failed", reason)
        self.changed.emit()

    @staticmethod
    def _notify(title, text):
        """Show a desktop notification, because Quick Settings is usually closed."""
        notify(title, text)


def recorder_for(shell):
    """Return the shell-wide recorder, creating it on first use."""
    if getattr(shell, "_screen_recorder", None) is None:
        shell._screen_recorder = ScreenRecorder(shell)
    return shell._screen_recorder
