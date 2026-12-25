"""Download, build and update the Titans Cast Receiver from its GitHub repository.

There are no prebuilt releases, so this fetches the source and builds it in a
folder Titans owns. A receiver the user built or installed elsewhere is never
changed. Every step can be repeated: an interrupted download carries on where
it stopped the next time.
"""

import os
import shutil
import signal
import subprocess
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from Application.core import packages
from Application.ui.Settings.DebugLogging import log_error, log_info

REPOSITORY = "kenshin210/Titans-Cast-Reciever"
BRANCH = "main"
REQUIRED_PACKAGES = (
    "base-devel", "git", "cmake", "ninja", "pkgconf", "openssl", "ffmpeg", "sdl2",
    "libpulse", "avahi", "python", "mpv",
)
# Open Screen and its build tools take about 7.5 GB; leave room for the build itself.
REQUIRED_FREE_GB = 10
MAX_LOG_LINES = 400


def install_root():
    """Folder of the copy Titans downloads."""
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "titans-shell" / "titans-cast-receiver"


def binary_path():
    """The receiver program of the copy Titans downloads."""
    return install_root() / "build" / "titans-cast-receiver"


def openscreen_path():
    """The Open Screen receiver of the copy Titans downloads."""
    return install_root() / "third_party" / "openscreen-src" / "openscreen" / "out" / "Release" / "cast_receiver"


def is_installed():
    """True when the downloaded copy is completely built."""
    return all(path.is_file() and os.access(path, os.X_OK) for path in (binary_path(), openscreen_path()))


def missing_packages():
    """System packages the build still needs (packages provided by others count as installed)."""
    result = packages.run_pacman(["-T", "--", *REQUIRED_PACKAGES], timeout=15)
    if result.returncode not in (0, 127) or (result.returncode == 127 and not result.stdout.strip()):
        raise RuntimeError((result.stderr or "pacman could not check the required packages").strip())
    return [name for name in result.stdout.split() if name in REQUIRED_PACKAGES]


def preflight():
    """Check this PC can build the receiver. Returns the missing packages; raises RuntimeError if it cannot."""
    if not shutil.which("pacman"):
        raise RuntimeError("The automatic download needs Arch Linux (pacman). Build the receiver by hand instead.")
    if os.uname().machine != "x86_64":
        raise RuntimeError("The Titans Cast Receiver can only be built on x86_64 PCs.")
    folder = install_root()
    while not folder.exists():
        folder = folder.parent
    free = shutil.disk_usage(folder).free / 1e9
    if not openscreen_path().is_file() and free < REQUIRED_FREE_GB:
        raise RuntimeError(f"About {REQUIRED_FREE_GB} GB of free space is needed; only {free:.1f} GB is free.")
    missing = missing_packages()
    if missing and packages.elevation_prefix() is None:
        raise RuntimeError("Install these packages first: " + " ".join(missing))
    return missing


def build_steps(missing):
    """The commands to run, as (label, command, can be cancelled)."""
    root = install_root()
    url = f"https://github.com/{REPOSITORY}.git"
    steps = []
    if missing:
        steps.append((
            "Installing system packages",
            [*packages.elevation_prefix(), "pacman", "-S", "--needed", "--noconfirm", "--", *missing], False,
        ))
    if (root / ".git").is_dir():
        steps.append(("Checking for a newer version", ["git", "-C", str(root), "fetch", "--depth", "1", url, BRANCH], True))
        steps.append(("Applying the new version", ["git", "-C", str(root), "reset", "--hard", "FETCH_HEAD"], True))
    else:
        steps.append(("Downloading Titans Cast", ["git", "clone", "--depth", "1", "--branch", BRANCH, url, str(root)], True))
    # Scripts are run through bash: files uploaded on the GitHub website lose their executable flag.
    steps.append(("Downloading and building Open Screen (the long step)",
                  ["bash", str(root / "scripts" / "bootstrap_openscreen.sh")], True))
    # Not scripts/build.sh: it needs the tests folder, which is not in the repository.
    steps.append(("Preparing the receiver build", [
        "cmake", "-S", str(root), "-B", str(root / "build"), "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_TESTS=OFF"], True))
    steps.append(("Building the receiver", ["cmake", "--build", str(root / "build"), f"-j{os.cpu_count() or 2}"], True))
    return steps


class CastInstaller(QObject):
    """Runs the download and build in the background and reports progress."""

    changed = pyqtSignal()
    finished = pyqtSignal(bool)
    _progress = pyqtSignal(str, str)
    _done = pyqtSignal(bool, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.running = False
        self.step = ""
        self.last_line = ""
        self.message = ""
        self.log = []
        self.can_cancel = False
        self._cancelled = False
        self._process = None
        self._lock = threading.Lock()
        self._progress.connect(self._on_progress)
        self._done.connect(self._on_done)

    def start(self, missing):
        """Start installing; ``missing`` comes from preflight()."""
        if self.running:
            return
        self.running, self._cancelled, self.message, self.log = True, False, "", []
        self.step, self.last_line = "Starting", ""
        steps = build_steps(missing)
        log_info("Titans Cast download started.")
        threading.Thread(target=self._run, args=(steps,), daemon=True).start()
        self.changed.emit()

    def cancel(self):
        """Stop the current step. What is already downloaded is kept for the next try."""
        with self._lock:
            self._cancelled = True
            process = self._process if self.can_cancel else None
        if process is not None and process.poll() is None:
            self._signal(process, signal.SIGTERM)
            timer = threading.Timer(5, self._signal, (process, signal.SIGKILL))
            timer.daemon = True
            timer.start()

    @staticmethod
    def _signal(process, number):
        try:
            os.killpg(process.pid, number)
        except (ProcessLookupError, PermissionError):
            pass

    # ----- worker thread ---------------------------------------------------
    def _run(self, steps):
        try:
            install_root().parent.mkdir(parents=True, exist_ok=True)
            for number, (label, command, can_cancel) in enumerate(steps, 1):
                title = f"Step {number} of {len(steps)}: {label}"
                code = self._run_step(title, command, can_cancel)
                if self._cancelled:
                    self._done.emit(False, "Download cancelled. Start it again to carry on where it stopped.")
                    return
                if code != 0:
                    self._done.emit(False, f"{label} failed (exit code {code}).")
                    return
            if not is_installed():
                self._done.emit(False, "The build finished but the receiver program is missing.")
                return
            self._done.emit(True, "Titans Cast is installed and ready to start.")
        except Exception as error:
            self._done.emit(False, f"The download failed: {error}")

    def _run_step(self, title, command, can_cancel):
        self._progress.emit(title, "")
        with self._lock:
            if self._cancelled:
                return -1
            environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace", start_new_session=True, env=environment,
            )
            self._process, self.can_cancel = process, can_cancel
        for line in process.stdout:
            line = line.strip()
            if line:
                self._progress.emit(title, line)
        code = process.wait()
        with self._lock:
            self._process = None
            self.can_cancel = False
        return code

    # ----- GUI thread --------------------------------------------------------
    def _on_progress(self, step, line):
        self.step, self.last_line = step, line
        if line:
            self.log.append(line)
            del self.log[:-MAX_LOG_LINES]
        self.changed.emit()

    def _on_done(self, success, message):
        self.running, self.message = False, message
        if success:
            log_info(message)
        elif not self._cancelled:
            log_error(message, details="\n".join(self.log[-40:]))
        self.changed.emit()
        self.finished.emit(success)
