"""Runs JellyfinPassthrough.sh for the settings page.

The script does all the work (detection, backups, changes, rollback). It never
asks questions here: the page shows a dry run first and asks the user, and only
then starts the changing command.
"""

import os
import re
from pathlib import Path

from PyQt6.QtCore import QObject, QProcess, QProcessEnvironment, pyqtSignal

from Application.core.config import PROJECT_ROOT
from Application.ui.Settings.DebugLogging import log_info, log_warning

SCRIPT = PROJECT_ROOT / "JellyfinPassthrough.sh"
ACTIONS = {
    "check": ("--check",),
    "preview": ("--configure", "--dry-run"),
    "apply": ("--configure", "--yes"),
    "undo_preview": ("--rollback", "--dry-run", "--yes"),
    "undo": ("--rollback", "--yes"),
}
CHANGING_ACTIONS = {"apply", "undo"}
MAX_OUTPUT_CHARS = 200_000
_TIME_PREFIX = re.compile(r"^\d\d:\d\d:\d\d ", re.MULTILINE)


def has_backup():
    """True when an earlier configuration can be undone."""
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    try:
        return any(
            entry.is_dir() and not entry.name.endswith(".restored")
            for entry in (Path(state) / "titans-jellyfin-passthrough" / "backups").iterdir()
        )
    except OSError:
        return False


class JellyfinPassthrough(QObject):
    """One run of the script at a time, kept on the shell so it outlives the page."""

    changed = pyqtSignal()
    finished = pyqtSignal(str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = None
        self.action = ""
        self.output = ""

    @property
    def changing(self):
        """True while settings are being written or restored."""
        return self.process is not None and self.action in CHANGING_ACTIONS

    def start(self, action, alsa_direct=False):
        """Run one of ACTIONS unless another run is active."""
        if self.process is not None:
            return
        arguments = [str(SCRIPT), *ACTIONS[action]]
        if alsa_direct and action in ("preview", "apply"):
            arguments.append("--alsa-direct")
        self.action, self.output = action, ""
        process = QProcess(self)
        self.process = process
        environment = QProcessEnvironment.systemEnvironment()
        # No Zenity windows: questions are asked by the settings page.
        environment.remove("TITANS_SETUP_GUI")
        process.setProcessEnvironment(environment)
        process.setStandardInputFile(QProcess.nullDevice())
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self._read)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._error)
        log_info(f"Jellyfin passthrough: {action} started.")
        self.changed.emit()
        process.start("bash", arguments)

    def _read(self):
        text = bytes(self.process.readAllStandardOutput()).decode("utf-8", "replace")
        self.output = (self.output + _TIME_PREFIX.sub("", text))[-MAX_OUTPUT_CHARS:]
        self.changed.emit()

    def _finished(self, exit_code, exit_status):
        self._read()
        self._done(exit_status == QProcess.ExitStatus.NormalExit and exit_code == 0)

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.output = f"Could not start the tool: {self.process.errorString()}"
            self._done(False)

    def _done(self, success):
        process, self.process = self.process, None
        process.deleteLater()
        (log_info if success else log_warning)(
            f"Jellyfin passthrough: {self.action} {'finished' if success else 'reported a problem'}."
        )
        self.changed.emit()
        self.finished.emit(self.action, success)


def passthrough_for(shell):
    """Return the shell-wide runner, creating it on first use."""
    if getattr(shell, "_jellyfin_passthrough", None) is None:
        shell._jellyfin_passthrough = JellyfinPassthrough(shell)
    return shell._jellyfin_passthrough
