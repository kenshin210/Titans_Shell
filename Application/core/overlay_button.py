"""Controller button that opens the Control Centre, also over a running app.

The button is read from the Linux input devices next to every other program, so
it works while a game or Moonlight uses the controller. Normally that is the
Xbox (Guide) button. When something else needs that button, View + Menu held
together is used instead and ``conflict_changed`` says why.

While the Control Centre is open over an app that reads the controller itself,
``set_capture(True)`` takes the controller away from that app and reports its
input here, so moving through the menu does not also move the game.
"""

import os
import select
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal

from Application.ui.Settings.DebugLogging import log_info, log_warning

AUTOMATIC, XBOX, VIEW_MENU, OFF = "Automatic", "Xbox button", "View + Menu", "Off"
MODES = (AUTOMATIC, XBOX, VIEW_MENU, OFF)

# The Xbox button counts when it is released soon enough and nothing else was
# pressed: holding it does nothing, and Xbox + B opens the keyboard.
TAP_SECONDS = 1.5
# Long enough that a game's own View + Menu press does not open the menu.
HOLD_SECONDS = 0.6
# Steam adds a copy of each controller; both report the same press.
REPEAT_GUARD_SECONDS = 0.4
RESCAN_SECONDS = 2.0
CONFLICT_CHECK_SECONDS = 4.0

# Desktop parts that open every controller without using its buttons, and
# browsers, where the Xbox button does nothing.
_HARMLESS = {
    "kwin_wayland", "kwin_x11", "Xorg", "Xwayland", "systemd-logind", "kded6", "kglobalacceld",
    "firefox", "firefox-bin", "firefox-esr", "chromium", "chrome", "brave", "vivaldi-bin",
    "plasmashell", "systemsettings",
}


def describe(mode, conflict):
    """Return how to open the Control Centre right now, as a short instruction."""
    if mode == OFF:
        return ""
    if mode == VIEW_MENU or (mode == AUTOMATIC and conflict):
        return "hold View + Menu"
    return "press the Xbox button"


def raw_button_numbers(codes):
    """Number the buttons of a device the way the controller profiles do.

    Profiles store SDL joystick numbers: buttons in order of their Linux code.
    """
    return {code: number for number, code in enumerate(sorted(code for code in codes if code >= 0x120))}


def _process_name(pid):
    """Return the command name of a process, or an empty string."""
    try:
        return Path(f"/proc/{pid}/comm").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def controller_user(paths):
    """Return the name of another program that has one of the controllers open, or None.

    Steam counts as soon as it runs: it always watches the Xbox button.
    """
    nodes = set(paths)
    for path in paths:
        device = Path("/sys/class/input") / Path(path).name / "device"
        nodes.update(f"/dev/input/{node.name}" for node in device.glob("js*"))
        # Bluetooth and PlayStation controllers can also be read past the input system.
        nodes.update(f"/dev/{node.name}" for node in device.resolve().glob("../../hidraw/hidraw*"))
    own_pid = os.getpid()
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit() or int(entry.name) == own_pid:
            continue
        name = _process_name(entry.name)
        if name == "steam":
            return "Steam"
        if name in _HARMLESS:
            continue
        try:
            for link in os.scandir(f"/proc/{entry.name}/fd"):
                if os.readlink(link.path) in nodes:
                    return name or "Another application"
        except OSError:
            continue  # Another user's process, or it just ended.
    return None


class _Pad:
    """One controller: its device and what is held down on it."""

    def __init__(self, device, evdev):
        """Read the layout of an opened controller."""
        codes = evdev.ecodes
        capabilities = device.capabilities()
        keys = capabilities.get(codes.EV_KEY, [])
        self.device = device
        self.numbers = raw_button_numbers(keys)
        self.guide = codes.BTN_MODE if codes.BTN_MODE in keys else None
        self.held = set()
        self.guide_since = None
        self.combo_since = None
        self.combo_done = False
        self.grabbed = False
        # Stick axes 0 and 1 of a profile are the first two that are not a D-pad.
        self.sticks = {}
        number = 0
        for code, info in sorted(capabilities.get(codes.EV_ABS, [])):
            if codes.ABS_HAT0X <= code <= codes.ABS_HAT3Y:
                continue
            if number < 2:
                middle = (info.max + info.min) / 2
                self.sticks[code] = (number, middle, (info.max - info.min) / 4 or 1)
            number += 1
        self.stick_input = {}


class OverlayButtonListener(QThread):
    """Watch the controllers for the Control Centre button."""

    activated = pyqtSignal()
    conflict_changed = pyqtSignal(str)
    captured_input = pyqtSignal(str)

    def __init__(self, parent=None):
        """Prepare the listener; ``configure`` and ``start`` make it work."""
        super().__init__(parent)
        self._stop_event = threading.Event()
        self._capture = threading.Event()
        self._recheck = threading.Event()
        self._mode = AUTOMATIC
        self._app_reason = ""
        self._bindings = {}
        self.conflict = ""
        self._last_activation = 0.0

    def configure(self, mode=None, bindings=None, app_reason=None):
        """Change the chosen button, the controller profile or the running app's own use of it."""
        if mode is not None:
            self._mode = mode if mode in MODES else AUTOMATIC
        if bindings is not None:
            self._bindings = dict(bindings)
        if app_reason is not None:
            self._app_reason = app_reason
        self._recheck.set()

    @property
    def mode(self):
        """The button chosen in Settings."""
        return self._mode

    def set_capture(self, enabled):
        """Keep the controllers for the Control Centre, or give them back."""
        if enabled:
            self._capture.set()
        else:
            self._capture.clear()

    def stop(self):
        """Ask the thread to end."""
        self._stop_event.set()

    def _uses_combo(self):
        """True while View + Menu opens the Control Centre."""
        return self._mode == VIEW_MENU or (self._mode == AUTOMATIC and bool(self.conflict))

    def _activate(self):
        """Report the button once per press."""
        now = time.monotonic()
        if now - self._last_activation >= REPEAT_GUARD_SECONDS:
            self._last_activation = now
            self.activated.emit()

    def _find_conflict(self, pads):
        """Return why the Xbox button cannot be used now, or an empty string."""
        if self._mode != AUTOMATIC or not pads:
            return ""
        for pad in pads.values():
            action = self._bindings.get(f"button:{pad.numbers.get(pad.guide)}")
            if action == "close_app":
                if self._app_reason:
                    return self._app_reason
            elif action not in (None, "control_centre"):
                return f"your controller profile uses the Xbox button for {action.replace('_', ' ')}"
        user = controller_user(list(pads))
        return f"{user} is using the controller" if user else ""

    def run(self):
        """Read the controllers until stopped."""
        try:
            import evdev
        except Exception as error:
            log_warning("The controller button for the Control Centre needs python-evdev.", details=str(error))
            return
        pads = {}
        ignored = set()
        next_scan = next_check = 0.0
        try:
            while not self._stop_event.is_set():
                now = time.monotonic()
                if now >= next_scan:
                    next_scan = now + RESCAN_SECONDS
                    if self._scan(evdev, pads, ignored):
                        next_check = 0.0
                if now >= next_check or self._recheck.is_set():
                    self._recheck.clear()
                    next_check = now + CONFLICT_CHECK_SECONDS
                    conflict = self._find_conflict(pads)
                    if conflict != self.conflict:
                        self.conflict = conflict
                        self.conflict_changed.emit(conflict)
                self._sync_capture(pads)
                if not pads:
                    self._stop_event.wait(0.3)
                    continue
                try:
                    readable, _, _ = select.select([pad.device for pad in pads.values()], [], [], 0.1)
                except (OSError, ValueError):
                    self._drop_dead(pads)
                    continue
                for device in readable:
                    pad = pads.get(device.path)
                    try:
                        for event in device.read():
                            self._handle(pad, event, evdev.ecodes)
                    except OSError:
                        self._close(pads, device.path)
                self._check_combo(pads, evdev.ecodes)
        finally:
            for path in list(pads):
                self._close(pads, path)

    def _scan(self, evdev, pads, ignored):
        """Open new controllers and forget removed ones; returns whether anything changed."""
        try:
            paths = set(evdev.list_devices())
        except OSError:
            return False
        changed = False
        ignored &= paths
        for path in set(pads) - paths:
            self._close(pads, path)
            changed = True
        for path in paths - set(pads) - ignored:
            try:
                device = evdev.InputDevice(path)
            except OSError:
                continue
            if evdev.ecodes.BTN_SOUTH not in device.capabilities().get(evdev.ecodes.EV_KEY, ()):
                device.close()
                ignored.add(path)
                continue
            pads[path] = _Pad(device, evdev)
            log_info(f"Control Centre button: watching {device.name}.")
            changed = True
        return changed

    @staticmethod
    def _close(pads, path):
        """Close a controller; a captured one is given back by closing it."""
        pad = pads.pop(path, None)
        if pad is not None:
            try:
                pad.device.close()
            except OSError:
                pass

    def _drop_dead(self, pads):
        """Close controllers whose device is gone."""
        for path, pad in list(pads.items()):
            try:
                os.fstat(pad.device.fd)
            except (OSError, ValueError, TypeError):
                self._close(pads, path)

    def _sync_capture(self, pads):
        """Take or return controllers, only while nothing is held.

        Otherwise the app would never see the held button being released.
        """
        wanted = self._capture.is_set()
        for pad in pads.values():
            if pad.grabbed == wanted or pad.held:
                continue
            try:
                pad.device.grab() if wanted else pad.device.ungrab()
            except OSError as error:
                log_warning(f"Could not {'take' if wanted else 'return'} the controller: {error}")
            pad.grabbed = wanted
            pad.stick_input.clear()

    def _handle(self, pad, event, codes):
        """Follow one input event."""
        if event.type == codes.EV_KEY and event.value in (0, 1):
            self._handle_button(pad, event.code, bool(event.value), codes)
        elif event.type == codes.EV_ABS and pad.grabbed:
            self._handle_axis(pad, event.code, event.value, codes)

    def _handle_button(self, pad, code, pressed, codes):
        """Follow a button: the Xbox button itself, or input for the open menu."""
        now = time.monotonic()
        if code == pad.guide:
            if pressed:
                pad.guide_since = now if not pad.held else None
            elif pad.guide_since is not None:
                quick = now - pad.guide_since <= TAP_SECONDS
                pad.guide_since = None
                # The Xbox button always works while the menu is the only one listening.
                if quick and self._mode != OFF and (pad.grabbed or not self._uses_combo()):
                    self._activate()
        elif pressed:
            pad.guide_since = None
        pad.held.add(code) if pressed else pad.held.discard(code)

        combo = {codes.BTN_SELECT, codes.BTN_START}
        if pad.held == combo and self._uses_combo():
            pad.combo_since = pad.combo_since or now
        else:
            pad.combo_since = None
            if not pad.held:
                pad.combo_done = False
        if pressed and pad.grabbed and code != pad.guide and code in pad.numbers:
            self.captured_input.emit(f"button:{pad.numbers[code]}")

    def _check_combo(self, pads, codes):
        """Fire once View + Menu has been held long enough."""
        now = time.monotonic()
        for pad in pads.values():
            if pad.combo_since and not pad.combo_done and now - pad.combo_since >= HOLD_SECONDS:
                pad.combo_done = True
                self._activate()

    def _handle_axis(self, pad, code, value, codes):
        """Turn D-pad and left stick movement into profile input names."""
        if code in (codes.ABS_HAT0X, codes.ABS_HAT0Y):
            names = ("left", "right") if code == codes.ABS_HAT0X else ("up", "down")
            if value:
                self.captured_input.emit(f"hat:{names[value > 0]}")
            return
        if code not in pad.sticks:
            return
        number, middle, threshold = pad.sticks[code]
        distance = value - middle
        name = None
        if abs(distance) >= threshold:
            name = f"axis:{number}:{'positive' if distance > 0 else 'negative'}"
        if name != pad.stick_input.get(code):
            pad.stick_input[code] = name
            if name:
                self.captured_input.emit(name)
