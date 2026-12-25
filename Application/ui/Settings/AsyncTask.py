import subprocess
import time

from PyQt6 import sip
from PyQt6.QtCore import QThread, pyqtSignal

from Application.core import packages
from Application.ui.Settings.DebugLogging import log_warning


def run_command(command, timeout=10, input_text=None):
    """Run a command and capture its output, returning a CompletedProcess with code 127 instead of raising on OS errors or timeouts."""
    try:
        return subprocess.run(
            command,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return subprocess.CompletedProcess(command, 127, "", str(error))


def command_error(result):
    """Best available error text from a completed command."""
    text = (result.stderr or result.stdout or "unknown error").strip()
    return packages.explain_failure(text) if "pacman" in result.args else text


class AsyncTask(QThread):
    """Runs a callable off the UI thread and emits its return value."""

    done = pyqtSignal(object)

    def __init__(self, function, parent=None):
        """Store the callable to execute on the worker thread."""
        super().__init__(parent)
        self._function = function

    def run(self):
        """Execute the callable and emit its result, or the exception instead of crashing the thread."""
        try:
            self.done.emit(self._function())
        except Exception as error:  # surfaced to the UI instead of crashing the thread
            self.done.emit(error)


# Threads are owned here, not by the widget, so closing a settings page
# while a command is running cannot destroy a live QThread.
_ACTIVE_TASKS = set()


def cleanup_all_tasks(timeout_ms=5000):
    """Wait up to the shared deadline; return False if work is still running."""
    deadline = time.monotonic() + timeout_ms / 1000
    for task in list(_ACTIVE_TASKS):
        if task.isRunning():
            remaining_ms = max(0, int((deadline - time.monotonic()) * 1000))
            if not task.wait(remaining_ms):
                log_warning("An asynchronous task is still running; shell shutdown postponed.")
                return False
    return True


class TaskRunnerMixin:
    """Runs a callable off the UI thread and delivers the result to a callback."""

    def run_async(self, function, callback):
        """Start an AsyncTask for the callable and deliver its result to the callback."""
        task = AsyncTask(function)
        _ACTIVE_TASKS.add(task)

        def finish(result):
            """Deliver the result unless the owning widget was already deleted."""
            if not sip.isdeleted(self):
                callback(result)

        def release():
            """Drop the module-level ownership and delete the finished thread."""
            _ACTIVE_TASKS.discard(task)
            task.deleteLater()

        task.done.connect(finish)
        task.finished.connect(release)
        task.start()
        return task
