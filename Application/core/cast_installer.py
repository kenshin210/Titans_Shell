"""Download, build and update the Titans Cast Receiver from its GitHub repository.

There are no prebuilt releases, so this fetches the source and builds it in a
folder Titans owns. A receiver the user built or installed elsewhere is never
changed. Every step can be repeated: an interrupted download carries on where
it stopped the next time.

The package list comes from the receiver's own install script, read after the
newest source is fetched, so an update that needs a new package is noticed
before anything is built.
"""

import os
import re
import shutil
import signal
import subprocess
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from Application.core import admin_helper, packages
from Application.ui.Settings.DebugLogging import log_error, log_info, log_warning

REPOSITORY = "kenshin210/Titans-Cast-Reciever"
BRANCH = "main"
# Used until the source, which has its own list, is on this PC.
REQUIRED_PACKAGES = (
    "base-devel", "git", "cmake", "ninja", "pkgconf", "openssl", "ffmpeg", "sdl2",
    "libpulse", "avahi", "python", "mpv",
)
PACKAGE_SCRIPT = Path("scripts") / "install_arch_dependencies.sh"
# In the receiver's list, but not needed for the parts Titans builds and uses:
# its own tray icon and test sender. The sound server is the user's choice.
NOT_NEEDED = {"python-pyqt6", "opus", "libvpx", "pipewire-pulse"}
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


def required_packages():
    """Every package the source on this PC needs, or the built-in list when it is not here yet."""
    script = install_root() / PACKAGE_SCRIPT
    try:
        text = script.read_text(encoding="utf-8")
    except FileNotFoundError:
        return REQUIRED_PACKAGES
    except (OSError, UnicodeDecodeError) as error:
        log_warning(f"The Titans Cast package list could not be read: {error}")
        return REQUIRED_PACKAGES
    match = re.search(r"^packages=\(\n(.*?)^\)", text, re.MULTILINE | re.DOTALL)
    names = [line.split("#", 1)[0].strip() for line in match.group(1).splitlines()] if match else []
    names = [name for name in names if name]
    if not names or not all(packages.valid_package_name(name) for name in names):
        log_warning("The Titans Cast package list was not understood; the built-in list is used.")
        return REQUIRED_PACKAGES
    # The built-in list stays in: a package forgotten in the script would only show up as a failed build.
    return tuple(dict.fromkeys(name for name in (*REQUIRED_PACKAGES, *names) if name not in NOT_NEEDED))


def missing_packages():
    """System packages the receiver still needs (packages provided by others count as installed)."""
    names = required_packages()
    result = packages.run_pacman(["-T", "--", *names], timeout=15)
    if result.returncode not in (0, 127) or (result.returncode == 127 and not result.stdout.strip()):
        raise RuntimeError((result.stderr or "pacman could not check the required packages").strip())
    listed = set(result.stdout.split())
    return [name for name in names if name in listed]


def missing_libraries(programs=None):
    """Libraries the built programs no longer find, for example after a system update replaced FFmpeg."""
    missing = set()
    for program in map(Path, programs or (binary_path(), openscreen_path())):
        if not program.is_file():
            continue
        try:
            result = subprocess.run(
                ["ldd", str(program)], capture_output=True, text=True, timeout=15, check=False,
                env={**os.environ, "LC_ALL": "C"},
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError(f"The receiver program could not be checked: {error}") from error
        missing.update(re.findall(r"^\s*(\S+) => not found", result.stdout, re.MULTILINE))
    return sorted(missing)


def health_problem():
    """Describe why the downloaded copy cannot work right now, or return ''."""
    if not is_installed():
        return ""
    problems = []
    missing = missing_packages() if shutil.which("pacman") else []
    if missing:
        problems.append("Titans Cast needs packages that are not installed: " + ", ".join(missing) + ".")
    libraries = missing_libraries()
    if libraries:
        problems.append(
            "A system update replaced libraries Titans Cast was built with (" + ", ".join(libraries) + ")."
        )
    if problems:
        problems.append("Press Update Titans Cast to fix this.")
    return " ".join(problems)


def _git(*arguments, folder=None):
    """Run a quick local git command in the source folder."""
    return subprocess.run(
        ["git", "-C", str(folder or install_root()), *arguments],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=False,
    )


def _built_marker():
    """File that names the version the programs were completely built from."""
    return install_root() / "build" / "titans-built-version"


def is_current():
    """True when the downloaded source is completely built and still works."""
    try:
        built = _built_marker().read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return False
    return (
        bool(built) and built == _git("rev-parse", "HEAD").stdout.strip()
        and is_installed() and not missing_libraries()
    )


def _take_patches_off():
    """Undo our Open Screen patches before their files change.

    The build script can only undo the patches it still has; an update that
    changes one would leave the old version in the way of the new one.
    """
    source = install_root() / "third_party" / "openscreen-src" / "openscreen"
    if not (source / ".git").is_dir():
        return
    for patch in sorted((install_root() / "packaging" / "openscreen").glob("*.patch"), reverse=True):
        if _git("apply", "--reverse", "--check", str(patch), folder=source).returncode == 0:
            _git("apply", "--reverse", str(patch), folder=source)


def _failure_reason(lines):
    """Pick the line that explains a failed step."""
    text = "\n".join(lines)
    if re.search(r"Could not resolve host|unable to access|Connection (timed out|refused)", text):
        return "GitHub or Google's source server could not be reached. Check the internet connection."
    reasons = [line for line in lines if re.search(r"\b(error|fatal)\b", line, re.IGNORECASE)]
    return (reasons or lines or [""])[-1][-300:]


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
    if missing and admin_helper.problem():
        raise RuntimeError(f"Titans Cast needs packages that are not installed ({' '.join(missing)}). "
                           + admin_helper.problem())
    return missing


def package_step(missing):
    """The command that installs the packages the user agreed to, as (label, command, can be cancelled)."""
    return "Installing system packages", admin_helper.command("install-package", missing), False


def source_step():
    """The command that fetches the newest source."""
    root = install_root()
    url = f"https://github.com/{REPOSITORY}.git"
    if (root / ".git").is_dir():
        return ("Checking for a newer version", ["git", "-C", str(root), "fetch", "--depth", "1", url, BRANCH], True)
    return ("Downloading Titans Cast",
            ["git", "clone", "--depth", "1", "--branch", BRANCH, url, str(root)], True)


def build_steps():
    """The commands that build the downloaded source."""
    root = install_root()
    return [
        # Scripts are run through bash: files uploaded on the GitHub website lose their executable flag.
        ("Downloading and building Open Screen (the long step)",
         ["bash", str(root / "scripts" / "bootstrap_openscreen.sh")], True),
        # Not scripts/build.sh: it needs the tests folder, which is not in the repository.
        ("Preparing the receiver build", [
            "cmake", "-S", str(root), "-B", str(root / "build"), "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_TESTS=OFF"],
         True),
        ("Building the receiver", ["cmake", "--build", str(root / "build"), f"-j{os.cpu_count() or 2}"], True),
    ]


class _Stopped(Exception):
    """Ends the work with a message for the user."""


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
        # True for work Titans started by itself; it must not slow down what the user does.
        self.background = False
        # True when the new version needs packages the user has not been asked about.
        self.needs_approval = False
        self._cancelled = False
        self._process = None
        self._lock = threading.Lock()
        self._total = self._number = 0
        self._output = []
        self._progress.connect(self._on_progress)
        self._done.connect(self._on_done)

    @property
    def cancelled(self):
        """True when the last work ended because somebody stopped it."""
        return self._cancelled

    def start(self, missing, background=False):
        """Start installing; ``missing`` comes from preflight()."""
        if self.running:
            return
        self.background = background
        self.running, self._cancelled, self.message, self.log = True, False, "", []
        self.step, self.last_line, self.needs_approval = "Starting", "", False
        log_info("Titans Cast download started.")
        threading.Thread(target=self._run, args=(list(missing),), daemon=True).start()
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
    def _run(self, approved):
        """Do all the work; ``approved`` are the packages the user agreed to install."""
        try:
            self._done.emit(True, self._install(approved))
        except _Stopped as stopped:
            self._done.emit(False, str(stopped))
        except Exception as error:
            self._done.emit(False, f"The download failed: {error}")

    def _install(self, approved):
        """Fetch, check, build and check again. Returns the message for the user."""
        install_root().parent.mkdir(parents=True, exist_ok=True)
        self._total = 4 + bool(approved)
        self._number = 0
        if approved:
            self._do(package_step(approved))
            still_missing = [name for name in missing_packages() if name in approved]
            if still_missing:
                raise _Stopped("These packages were not installed: " + ", ".join(still_missing) + ".")

        updating = (install_root() / ".git").is_dir()
        self._do(source_step())
        if updating:
            self._apply_new_source()

        # The version just fetched can need more than the one this PC had.
        missing = missing_packages()
        if missing:
            self.needs_approval = True
            raise _Stopped(
                "The newest Titans Cast also needs: " + ", ".join(missing) + ". "
                f"Press {'Update' if is_installed() else 'Download'} Titans Cast again to install them and continue."
            )
        if is_current():
            return "Titans Cast is up to date and everything it needs is installed."

        _built_marker().unlink(missing_ok=True)
        if missing_libraries():
            # The build tools do not notice replaced system libraries by themselves.
            self._progress.emit("Clearing the old build", "")
            shutil.rmtree(openscreen_path().parent)
            shutil.rmtree(binary_path().parent)
        for step in build_steps():
            self._do(step)

        if not is_installed():
            raise _Stopped("The build finished but the receiver program is missing.")
        libraries = missing_libraries()
        if libraries:
            raise _Stopped("The build finished, but the receiver cannot find: " + ", ".join(libraries) + ".")
        _built_marker().write_text(_git("rev-parse", "HEAD").stdout.strip() + "\n", encoding="utf-8")
        return "Titans Cast is installed, everything it needs is present, and it is ready to start."

    def _apply_new_source(self):
        """Switch the source to the version just fetched."""
        head, fetched = (_git("rev-parse", name).stdout.strip() for name in ("HEAD", "FETCH_HEAD"))
        if not fetched:
            raise _Stopped("The new version could not be read after downloading it.")
        if head != fetched:
            _take_patches_off()
        result = _git("reset", "--hard", fetched)
        if result.returncode:
            raise _Stopped(f"The new version could not be applied: {result.stderr.strip()[-300:]}")

    def _do(self, step):
        """Run one step; stops the work when it fails or the user cancelled."""
        label, command, can_cancel = step
        self._number += 1
        self._output = []
        code = self._run_step(f"Step {self._number} of {self._total}: {label}", command, can_cancel)
        if self._cancelled:
            raise _Stopped("Download cancelled. Start it again to carry on where it stopped.")
        if code != 0 and str(admin_helper.HELPER) in command:
            raise _Stopped(f"{label} failed. " + admin_helper.failure_text(code, "\n".join(self._output))[-600:])
        if code != 0:
            raise _Stopped(f"{label} failed (exit code {code}). {_failure_reason(self._output)}".strip())

    def _run_step(self, title, command, can_cancel):
        self._progress.emit(title, "")
        with self._lock:
            if self._cancelled:
                return -1
            if self.background and can_cancel and shutil.which("nice"):
                command = ["nice", "-n", "15", *command]
            environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C.UTF-8"}
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace", start_new_session=True, env=environment,
            )
            self._process, self.can_cancel = process, can_cancel
        for line in process.stdout:
            line = line.strip()
            if line:
                self._output.append(line)
                del self._output[:-MAX_LOG_LINES]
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
        elif self.needs_approval:
            log_info(message)
        elif not self._cancelled:
            log_error(message, details="\n".join(self.log[-40:]))
        self.changed.emit()
        self.finished.emit(success)
