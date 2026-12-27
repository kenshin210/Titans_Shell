"""Run and monitor the Titans Cast Receiver (Google Cast receiver for this PC).

The receiver is a separate program (titans-cast-receiver). Titans finds its
binary, starts it on request, reads its status over the receiver's JSON IPC
socket and reads or changes the receiver name in its config file.
"""

import json
import os
import shutil
import socket
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, QProcess, QTimer, pyqtSignal

from Application.core import cast_installer
from Application.ui.Settings.DebugLogging import log_warning

DEFAULT_RECEIVER_NAME = "Titans Cast"
BINARY_NAME = "titans-cast-receiver"
# Source checkouts searched when the receiver is not installed on PATH.
SOURCE_CHECKOUTS = (
    Path.home() / "Desktop" / "Titans-Cast-Reciever",
    Path.home() / "Desktop" / "Titans-Cast-Receiver",
    Path.home() / "Titans-Cast-Reciever",
    Path.home() / "Titans-Cast-Receiver",
)
STATUS_INTERVAL_MS = 5000
# Pauses before a receiver that ended by itself is started again. Right after
# the PC starts, for example, the network is often not connected yet.
RESTART_SECONDS = (5, 10, 20, 30, 60, 60, 120, 300)


def socket_path():
    """IPC socket path, chosen the same way as the receiver's titans-cast-ctl."""
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime) and os.access(runtime, os.W_OK | os.X_OK):
        return os.path.join(runtime, "titans-cast-receiver.sock")
    return f"/tmp/titans-cast-receiver-{os.getuid()}.sock"


def config_path():
    """The receiver's per-user config file (it creates it on first run)."""
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "titans-cast-receiver" / "config.json"


def send_command(command, timeout=1.5):
    """Send one IPC command to a running receiver and return its JSON reply."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(socket_path())
        client.sendall(json.dumps({"command": command}).encode("utf-8"))
        chunks = []
        while True:
            chunk = client.recv(4096)
            if not chunk:
                break
            chunks.append(chunk)
    return json.loads(b"".join(chunks).decode("utf-8"))


def query_status():
    """Return the running receiver's status dict, or None if none answers."""
    try:
        reply = send_command("status")
    except (OSError, ValueError):
        return None
    if not reply.get("ok"):
        return None
    status = reply.get("status")
    return status if isinstance(status, dict) else None


def read_config():
    """Return the receiver config as a dict ({} if missing or unreadable)."""
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def configured_name():
    """The receiver name senders will see, from its config file."""
    name = read_config().get("receiver_name")
    return name if isinstance(name, str) and name.strip() else DEFAULT_RECEIVER_NAME


def validate_name(name):
    """Return an error message for an unusable receiver name, or None."""
    if not name:
        return "Enter a receiver name."
    if len(name) > 64:
        return "The receiver name can be at most 64 characters."
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        return "The receiver name cannot contain control characters."
    return None


def write_config(data):
    """Write the receiver config file atomically."""
    path = config_path()
    data.setdefault("schema_version", 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def write_name(name):
    """Store a new receiver name in the receiver's config file."""
    data = read_config()
    data["receiver_name"] = name
    write_config(data)


def ensure_openscreen_path(binary):
    """Point the receiver at the Open Screen cast_receiver in its own checkout.

    A receiver built in a folder that was later moved or renamed still looks
    for cast_receiver at the old path. When the configured path is empty or
    missing and the checkout next to the binary has one, store that path.
    """
    checkout = Path(binary).resolve().parent.parent
    local = checkout / "third_party" / "openscreen-src" / "openscreen" / "out" / "Release" / "cast_receiver"
    if not local.is_file():
        return
    data = read_config()
    current = data.get("openscreen_receiver_path") or ""
    if current and Path(current).expanduser().is_file():
        return
    data["openscreen_receiver_path"] = str(local)
    try:
        write_config(data)
    except OSError as error:
        log_warning(f"Could not update the Titans Cast config: {error}")


def programs_of(binary):
    """The receiver program and, in a source folder, the Open Screen receiver built next to it."""
    checkout = Path(binary).resolve().parent.parent
    openscreen = checkout / "third_party" / "openscreen-src" / "openscreen" / "out" / "Release" / "cast_receiver"
    return [Path(binary), openscreen] if openscreen.is_file() else [Path(binary)]


def is_complete(binary):
    """False for a source folder without Open Screen, the part that does the casting.

    It is a separate, long build; without it the receiver ends right after its start.
    """
    checkout = Path(binary).resolve().parent.parent
    if not (checkout / "scripts" / "bootstrap_openscreen.sh").is_file() or len(programs_of(binary)) > 1:
        return True
    data = read_config()
    configured = data.get("openscreen_receiver_path")
    if isinstance(configured, str) and configured and Path(configured).expanduser().is_file():
        return True
    return bool(
        data.get("backend") == "native"
        or os.environ.get("TITANS_OPENSCREEN_RECEIVER") or shutil.which("cast_receiver")
    )


def find_binary(explicit=""):
    """Locate a titans-cast-receiver binary that can work on this PC, or return None."""
    candidates = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    on_path = shutil.which(BINARY_NAME)
    if on_path:
        candidates.append(Path(on_path))
    candidates.extend(root / "build" / BINARY_NAME for root in SOURCE_CHECKOUTS)
    if cast_installer.is_installed():
        candidates.append(cast_installer.binary_path())
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK) and is_complete(candidate):
            return str(candidate)
    return None


class TitansCastReceiver(QObject):
    """Owns the receiver process Titans starts and polls the receiver status."""

    changed = pyqtSignal()
    _status_ready = pyqtSignal(object)

    def __init__(self, shell):
        super().__init__(shell)
        self.shell = shell
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read_output)
        self.process.started.connect(self._started)
        self.process.errorOccurred.connect(self._error)
        self.process.finished.connect(self._finished)
        self.output = ""
        self.message = ""
        self.status = None  # last IPC status dict, None when unreachable
        self._polling = False
        self._wanted = False  # False once the receiver was stopped on purpose
        self._failures = 0
        self._restart_timer = QTimer(self)
        self._restart_timer.setSingleShot(True)
        self._restart_timer.timeout.connect(self._start_process)
        self._status_ready.connect(self._apply_status)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(STATUS_INTERVAL_MS)
        self.refresh()

    # ----- state ---------------------------------------------------------
    def owns_process(self):
        """True while a receiver started by Titans is running."""
        return self.process.state() != QProcess.ProcessState.NotRunning

    def is_retrying(self):
        """True while Titans waits before it starts a failed receiver again."""
        return self._restart_timer.isActive()

    def is_running(self):
        """True when a receiver answers on the IPC socket or Titans' copy is up."""
        return self.status is not None or self.owns_process()

    def name(self):
        """Name senders see: the live receiver's name, else the configured one."""
        if self.status and self.status.get("receiverName"):
            return str(self.status["receiverName"])
        return configured_name()

    def state_text(self):
        """Short human-readable state for the home screen and settings page."""
        if self.status is not None:
            state = str(self.status.get("state") or ("running" if self.status.get("running") else "stopped"))
            media = self.status.get("mediaPlayer")
            if isinstance(media, dict) and media.get("title"):
                return f"Playing: {media['title']}"
            return {"ready": "Ready to cast", "running": "Ready to cast"}.get(state, state.capitalize())
        if self.owns_process():
            return "Starting..."
        return "Off"

    # ----- control -------------------------------------------------------
    def start(self):
        """Start the receiver unless one is already running."""
        self._failures = 0
        self._start_process()

    def _start_process(self):
        self._restart_timer.stop()
        if self.owns_process():
            return
        if query_status() is not None:
            self.message = "A receiver is already running (started outside Titans)."
            self.refresh()
            return
        binary = find_binary(self.shell.config.get("_titans_cast_receiver_path", ""))
        autosetup = getattr(self.shell, "_titans_cast_autosetup", None)
        if not binary and autosetup is not None and autosetup.is_busy():
            self.message = "Titans Cast is being set up. It starts by itself when it is ready."
            self.changed.emit()
            return
        if not binary:
            self.message = (
                "No complete Titans Cast Receiver was found. Use Download Titans Cast in "
                "Settings > Applications > Titans Cast, or set the path of your own copy there."
            )
            log_warning(self.message)
            self.changed.emit()
            return
        ensure_openscreen_path(binary)
        self.output = ""
        self._wanted = True
        self.message = f"Starting {binary}..."
        self.changed.emit()
        self.process.start(binary, [])

    def stop(self):
        """Stop the receiver Titans started."""
        self._wanted = False
        self._restart_timer.stop()
        if self.owns_process():
            self.message = "Stopping the receiver..."
            self.changed.emit()
            self.process.terminate()
            QTimer.singleShot(5000, self._kill_if_running)
        else:
            self.message = "Receiver stopped."
            self.changed.emit()

    def shutdown(self):
        """Stop the receiver when Titans closes."""
        self.timer.stop()
        self._wanted = False
        self._restart_timer.stop()
        if self.owns_process():
            self.process.terminate()
            if not self.process.waitForFinished(4000):
                self.process.kill()
                self.process.waitForFinished(1000)

    def _kill_if_running(self):
        if self.owns_process():
            self.process.kill()

    # ----- status polling (off the GUI thread) -----------------------------
    def refresh(self):
        """Ask the receiver for its status in a background thread."""
        if self._polling:
            return
        self._polling = True
        threading.Thread(target=lambda: self._status_ready.emit(query_status()), daemon=True).start()

    def _apply_status(self, status):
        self._polling = False
        if status is not None and status.get("state") in ("ready", "streaming"):
            self._failures = 0
        if status != self.status:
            self.status = status
            self.changed.emit()

    # ----- process signals -------------------------------------------------
    def _read_output(self):
        text = bytes(self.process.readAllStandardOutput()).decode("utf-8", errors="replace")
        self.output = (self.output + text)[-4000:]

    def _started(self):
        self.message = "Receiver started."
        self.changed.emit()
        QTimer.singleShot(1500, self.refresh)

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.message = f"Could not start the receiver: {self.process.errorString()}"
            log_warning(self.message)
            self.changed.emit()

    def _finished(self, exit_code, exit_status):
        self._read_output()
        if not self._wanted or (exit_status == QProcess.ExitStatus.NormalExit and exit_code == 0):
            self.message = "Receiver stopped."
        else:
            tail = self.output.strip().splitlines()[-3:]
            self.message = f"Receiver stopped unexpectedly (exit {exit_code})"
            if tail:
                self.message += ": " + " ".join(tail)
            if not self._failures:
                log_warning(self.message)
            if self._failures < len(RESTART_SECONDS):
                pause = RESTART_SECONDS[self._failures]
                self._failures += 1
                self._restart_timer.start(int(pause * 1000))
                self.message += f"\nTrying again in {pause} seconds."
        self._wanted = False
        self.status = None
        self.changed.emit()
        self.refresh()


def receiver_for(shell):
    """Return the shell's shared receiver controller, creating it once."""
    receiver = getattr(shell, "_titans_cast_receiver", None)
    if receiver is None:
        receiver = TitansCastReceiver(shell)
        shell._titans_cast_receiver = receiver
    return receiver


def installer_for(shell):
    """Return the shell's shared installer, so a download survives closing the settings page."""
    installer = getattr(shell, "_titans_cast_installer", None)
    if installer is None:
        installer = cast_installer.CastInstaller(shell)
        installer.finished.connect(lambda success: _use_downloaded_copy(shell) if success else None)
        shell._titans_cast_installer = installer
    return installer


def _use_downloaded_copy(shell):
    """Prefer the copy the user just downloaded over any other receiver on this PC."""
    binary = str(cast_installer.binary_path())
    if find_binary(shell.config.get("_titans_cast_receiver_path", "")) != binary:
        shell.config["_titans_cast_receiver_path"] = binary
        shell.save_config_file()
