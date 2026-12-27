"""Set up the Titans Cast Receiver by itself on a PC that has no working one.

The receiver has no prebuilt release: its source and Google's Open Screen are
downloaded and built on the PC. This starts that work without being asked, keeps
trying when the connection is missing, and starts the receiver when it is ready.
It also rebuilds the downloaded copy after a system update broke it.

Packages it needs are installed too: the admin helper does that without a password.
"""

import shutil
import subprocess

from PyQt6.QtCore import QObject, QTimer

from Application.core import cast_installer, modules, titans_cast
from Application.ui.Settings.DebugLogging import log_info, log_warning

SETTING = "_titans_cast_auto_setup"
# Titans is up and the network usually connected by then.
START_DELAY_MS = 8000
# Pauses before a failed setup is tried again, then it waits for the next start.
RETRY_MINUTES = (1, 5, 15, 30)
# How often to look whether something only the user can solve has been solved.
WAIT_MINUTES = 10


class NeedsUser(RuntimeError):
    """The setup cannot go on by itself; the text says what to do."""


def is_enabled(config):
    """True when Titans may set up the receiver without being asked."""
    return bool(config.get(SETTING, True)) and modules.is_active(config, "titans_cast")


def connection_is_metered():
    """True when NetworkManager says the connection in use costs money per amount of data."""
    if not shutil.which("nmcli"):
        return False
    try:
        result = subprocess.run(
            ["nmcli", "-g", "GENERAL.METERED", "device", "show"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, check=False,
            env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"},
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return any(line.strip().startswith("yes") for line in result.stdout.splitlines())


def look(explicit_path=""):
    """Return the packages to install first, or None when a working receiver is there. Runs in a thread."""
    if titans_cast.query_status() is not None:
        return None
    binary = titans_cast.find_binary(explicit_path)
    if binary and not cast_installer.missing_libraries(titans_cast.programs_of(binary)):
        return None
    missing = cast_installer.preflight()
    if connection_is_metered():
        raise NeedsUser(
            "Titans Cast was not downloaded by itself: this connection is metered, and the download is about "
            "7.5 GB. Press Download Titans Cast to do it anyway."
        )
    return missing


class CastAutoSetup(QObject):
    """Decides when the shared installer runs without the user."""

    def __init__(self, shell):
        super().__init__(shell)
        self.shell = shell
        self.problem = ""  # why it is waiting for the user
        self._failures = 0
        self._looking = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._look)
        self.installer = titans_cast.installer_for(shell)
        self.installer.finished.connect(self._finished)

    def begin(self, delay=START_DELAY_MS):
        """Look soon whether the receiver has to be set up."""
        if is_enabled(self.shell.config):
            self._failures = 0
            self.timer.start(delay)

    def is_busy(self):
        """True while the receiver is being set up, or that is about to be checked."""
        return self.installer.running or self._looking or (self.timer.isActive() and not self.problem)

    def stop(self):
        """Do nothing more, and end work that was started here. What was downloaded is kept."""
        self.timer.stop()
        self.problem = ""
        if self.installer.running and self.installer.background:
            self.installer.cancel()

    def turn_off(self):
        """The user does not want this: stay off until it is switched on again."""
        self.shell.config[SETTING] = False
        self.shell.save_config_file()
        self.stop()

    def _look(self):
        if self._looking or not is_enabled(self.shell.config):
            return
        if self.installer.running:
            if self.installer.cancelled:  # Switched off and on again: wait until the old work has ended.
                self.timer.start(START_DELAY_MS)
            return
        self._looking = True
        path = self.shell.config.get("_titans_cast_receiver_path", "")
        self.shell.run_async(lambda: look(path), self._looked)

    def _looked(self, missing):
        self._looking = False
        if self.installer.running or not is_enabled(self.shell.config):
            return
        if isinstance(missing, Exception):
            if str(missing) != self.problem:
                log_warning(f"Titans Cast was not set up: {missing}")
            self.problem = self.installer.message = str(missing)
            self.installer.changed.emit()
            self.timer.start(WAIT_MINUTES * 60_000)
            return
        self.problem = ""
        if missing is not None:
            log_info("No working Titans Cast Receiver was found; setting it up in the background.")
            self.installer.start(missing, background=True)

    def _finished(self, success):
        """Start a finished receiver; try again later after a failure."""
        if success:
            self.problem, self._failures = "", 0
            self.timer.stop()
            if (modules.is_active(self.shell.config, "titans_cast")
                    and self.shell.config.get("_titans_cast_autostart", True)):
                titans_cast.receiver_for(self.shell).start()
            return
        if not self.installer.background or self.installer.cancelled or not is_enabled(self.shell.config):
            return
        if self.installer.needs_approval:
            self.problem = self.installer.message
            self.installer.changed.emit()
        elif self._failures < len(RETRY_MINUTES):
            self.timer.start(RETRY_MINUTES[self._failures] * 60_000)
            self._failures += 1
        else:
            self.problem = self.installer.message
            self.installer.changed.emit()


def setup_for(shell):
    """Return the shell's shared automatic setup, creating it once."""
    setup = getattr(shell, "_titans_cast_autosetup", None)
    if setup is None:
        setup = shell._titans_cast_autosetup = CastAutoSetup(shell)
    return setup
