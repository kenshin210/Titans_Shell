"""KDE Connect: list, pair and use phones and other PCs through kdeconnectd.

The blocking calls here run ``busctl`` and ``kdeconnect-cli`` and belong in a
background task. KdeConnectWatcher lives in the GUI thread and only listens for
the service's D-Bus signals.
"""

import json
import re
import subprocess
import time
from dataclasses import dataclass

from PyQt6.QtCore import QObject, QTimer, pyqtSignal, pyqtSlot

from Application.ui.Settings.AsyncTask import TaskRunnerMixin
from Application.ui.Settings.DebugLogging import log_warning

SERVICE = "org.kde.kdeconnect"
ROOT_PATH = "/modules/kdeconnect"
DAEMON = "org.kde.kdeconnect.daemon"
DEVICE = "org.kde.kdeconnect.device"
DEVICE_ID = re.compile(r"^[A-Za-z0-9_-]+$")
DEVICE_ICONS = {"phone": "📱", "smartphone": "📱", "tablet": "📱", "tv": "📺", "laptop": "💻", "desktop": "🖥"}


class KdeConnectError(RuntimeError):
    """A KDE Connect call failed; the message can be shown to the user."""


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    type: str = "phone"
    paired: bool = False
    reachable: bool = False
    # The other device asked to pair / we asked the other device.
    wants_pairing: bool = False
    waiting: bool = False
    key: str = ""
    battery: int = -1
    charging: bool = False

    @property
    def icon(self):
        return DEVICE_ICONS.get(self.type, "📱")

    def state_text(self):
        """Short description of the connection."""
        if self.wants_pairing:
            return f"Wants to pair (key {self.key})"
        if self.waiting:
            return f"Waiting for the other device to accept (key {self.key})"
        text = "Connected" if self.reachable else "Not reachable"
        if not self.paired:
            return "Available, not paired" if self.reachable else text
        if self.reachable and self.battery >= 0:
            text += f" · Battery {self.battery}%" + (" (charging)" if self.charging else "")
        return text


def _run(command, timeout=10):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        raise KdeConnectError(str(error)) from error
    if result.returncode != 0:
        raise KdeConnectError((result.stderr or result.stdout or "KDE Connect did not answer").strip())
    return result.stdout


def device_path(device_id):
    """D-Bus path of a device; refuses anything that is not a plain device ID."""
    if not DEVICE_ID.match(device_id or ""):
        raise KdeConnectError("Invalid device ID.")
    return f"{ROOT_PATH}/devices/{device_id}"


def _call(path, interface, method, *arguments):
    """Call a D-Bus method and return its first result (None if it has none)."""
    output = _run(["busctl", "--user", "--json=short", "call", SERVICE, path, interface, method, *arguments])
    if not output.strip():
        return None
    try:
        data = json.loads(output).get("data") or [None]
    except ValueError as error:
        raise KdeConnectError("KDE Connect sent an unreadable answer.") from error
    return data[0]


def _properties(path, interface):
    values = _call(path, "org.freedesktop.DBus.Properties", "GetAll", "s", interface) or {}
    return {name: value.get("data") for name, value in values.items()}


def announced_name():
    """The name other devices see for this PC."""
    return str(_call(ROOT_PATH, DAEMON, "announcedName") or "")


def read_device(device_id):
    """Read one device, with its battery level when it is connected and paired."""
    path = device_path(device_id)
    info = _properties(path, DEVICE)
    wants_pairing, waiting = bool(info.get("isPairRequestedByPeer")), bool(info.get("isPairRequested"))
    battery, charging = -1, False
    if info.get("isPaired") and info.get("isReachable"):
        try:
            level = _properties(f"{path}/battery", f"{DEVICE}.battery")
            battery, charging = int(level.get("charge", -1)), bool(level.get("isCharging"))
        except (KdeConnectError, TypeError, ValueError):
            pass  # The battery plugin is off or the device has no battery.
    return Device(
        device_id, str(info.get("name") or device_id), str(info.get("type") or "phone"),
        bool(info.get("isPaired")), bool(info.get("isReachable")), wants_pairing, waiting,
        str(info.get("verificationKey") or "") if wants_pairing or waiting else "", battery, charging,
    )


def list_devices():
    """Every known device: pairing requests first, then connected ones."""
    devices = []
    for device_id in _call(ROOT_PATH, DAEMON, "devices") or []:
        try:
            devices.append(read_device(device_id))
        except KdeConnectError:
            continue  # It disappeared while the list was being read.
    return sorted(devices, key=lambda d: (not d.wants_pairing, not (d.paired and d.reachable), not d.reachable, d.name.lower()))


def pairing_requests():
    """Devices that are asking to pair with this PC."""
    return [device for device in list_devices() if device.wants_pairing]


def typing_devices():
    """Names of the connected devices whose Remote input can type on this PC."""
    return [
        device.name for device in list_devices()
        if device.paired and device.reachable
        and _call(device_path(device.id), DEVICE, "hasPlugin", "s", "kdeconnect_mousepad")
    ]


def _has_silent_device():
    """True when the service lists a device but does not answer for it."""
    for device_id in _call(ROOT_PATH, DAEMON, "devices") or []:
        try:
            _properties(device_path(device_id), DEVICE)
        except KdeConnectError:
            return True
    return False


def search(attempts=5):
    """Look for devices on the network again.

    A search that meets an unpaired device which is already connected can leave
    it in KDE Connect's list without answering (seen with 26.12.0), and it would
    then be missing here. Searching again brings it back.
    """
    for _attempt in range(attempts):
        _run(["kdeconnect-cli", "--refresh"])
        time.sleep(1.5)
        if not _has_silent_device():
            return


def repair():
    """Search again when the service has stopped answering for a device."""
    if _has_silent_device():
        time.sleep(1)  # It may only just be connecting or leaving.
        if _has_silent_device():
            search()


def pair(device_id):
    _call(device_path(device_id), DEVICE, "requestPairing")


def accept(device_id):
    _call(device_path(device_id), DEVICE, "acceptPairing")


def reject(device_id):
    """Turn down a request, or withdraw our own."""
    _call(device_path(device_id), DEVICE, "cancelPairing")


def unpair(device_id):
    _call(device_path(device_id), DEVICE, "unpair")


def _command(device_id, *arguments):
    device_path(device_id)
    _run(["kdeconnect-cli", "--device", device_id, *arguments], timeout=20)


def ring(device_id):
    _command(device_id, "--ring")


def ping(device_id):
    _command(device_id, "--ping-msg", "Hello from Titans Shell")


def send_file(device_id, path):
    _command(device_id, "--share", str(path))


def send_clipboard(device_id):
    _command(device_id, "--send-clipboard")


class KdeConnectWatcher(QObject, TaskRunnerMixin):
    """Reports device changes and incoming pairing requests while the shell runs."""

    changed = pyqtSignal()
    requests = pyqtSignal(object)  # list of Device, possibly empty

    SIGNALS = ("deviceListChanged", "deviceVisibilityChanged", "pairingRequestsChanged")

    def __init__(self, parent=None):
        super().__init__(parent)
        self._bus = None
        self._checking = self._check_again = False
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.setInterval(200)
        self._delay.timeout.connect(self._refresh)

    def start(self):
        """Listen to the KDE Connect service, starting it if needed."""
        if self._bus is not None:
            return
        try:
            from PyQt6.QtDBus import QDBusConnection
        except ImportError as error:
            log_warning(f"KDE Connect pairing prompts are off: {error}")
            return
        bus = QDBusConnection.sessionBus()
        if not bus.isConnected():
            log_warning("KDE Connect pairing prompts are off: there is no D-Bus session.")
            return
        for name in self.SIGNALS:
            if not bus.connect(SERVICE, ROOT_PATH, DAEMON, name, self._signalled):
                log_warning(f"Could not listen for the KDE Connect signal {name}.")
        self._bus = bus
        self._refresh()

    def stop(self):
        """Stop listening. The KDE Connect service itself keeps running."""
        self._delay.stop()
        if self._bus is not None:
            for name in self.SIGNALS:
                self._bus.disconnect(SERVICE, ROOT_PATH, DAEMON, name, self._signalled)
            self._bus = None

    def check(self):
        """Look for changes now, for example after the shell wakes up."""
        if self._bus is not None:
            self._delay.start()

    @pyqtSlot()
    def _signalled(self):
        self._delay.start()  # Several signals usually arrive together.

    def _refresh(self):
        self.changed.emit()
        if self._checking:
            self._check_again = True
            return
        self._checking = True
        self.run_async(pairing_requests, self._show_requests)

    def _show_requests(self, result):
        self._checking = False
        if self._check_again:
            self._check_again = False
            self._delay.start()
        if self._bus is None:
            return
        if isinstance(result, Exception):
            log_warning(f"Could not read KDE Connect pairing requests: {result}")
            return
        self.requests.emit(result)
