"""Notice when the desktop asks for a password, for example polkit's window.

On KDE a small script inside KWin tells Titans over the user's own D-Bus session
that such a window opened, came to the front or closed. It sends nothing else: no
title, no text and no key press. The script also puts the Titans password keyboard
below that window, because on Wayland no program can move its own windows.
"""

import tempfile
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtClassInfo, pyqtSignal, pyqtSlot

from Application.ui.Settings.DebugLogging import log_info, log_warning

SERVICE, PATH, INTERFACE = "org.titans.Shell", "/PasswordWindows", "org.titans.PasswordWindows"
SCRIPT_NAME = "titans-password-windows"
KEYBOARD_TITLE = "Titans password keyboard"
# What the script reports.
CLOSED, OPEN, IN_FRONT = "closed", "open", "in-front"

SCRIPT = """
// polkit, the askpass programs of SSH, GnuPG, KWallet, and the network password window of KDE (kded6).
var programs = /polkit|policykit|askpass|pinentry|kwalletd|ksecretd|secretprompter|gcr-prompter|^(org\\.kde\\.)?kded6$/;
var lastState = "";

function isKeyboard(window) {
    return !!window && String(window.caption).indexOf("%(title)s") === 0;
}

function isPassword(window) {
    return !!window && (window.normalWindow || window.dialog)
        && programs.test(String(window.resourceClass).toLowerCase());
}

function topmost(matches, removed) {
    var windows = workspace.stackingOrder;
    for (var i = windows.length - 1; i >= 0; i--)
        if (matches(windows[i]) && !windows[i].deleted
            && !(removed && String(windows[i].internalId) === String(removed.internalId)))
            return windows[i];
    return null;
}

function report(removed) {
    var state = topmost(isPassword, removed) ? "%(open)s" : "%(closed)s";
    if (state === "%(open)s" && isPassword(workspace.activeWindow)) state = "%(front)s";
    if (state === lastState) return;
    lastState = state;
    callDBus("%(service)s", "%(path)s", "%(interface)s", "changed", state);
}

function place(window, x, y, width, height) {
    window.frameGeometry = {x: Math.round(x), y: Math.round(y), width: Math.round(width), height: Math.round(height)};
}

function arrange() {
    var keyboard = topmost(isKeyboard), password = topmost(isPassword);
    if (!keyboard || !password) return;
    keyboard.keepAbove = true;
    keyboard.skipTaskbar = true;
    keyboard.skipSwitcher = true;
    var area = workspace.clientArea(KWin.MaximizeArea, password);
    var keys = keyboard.frameGeometry, form = password.frameGeometry;
    // On a low screen the keyboard gets smaller, as far as its keys allow.
    var full = form.width >= area.width && form.height + keys.height > area.height;
    var wanted = full ? area.height / 2 : form.height;
    var lowest = Math.min(keys.height, keyboard.minSize ? keyboard.minSize.height : keys.height);
    var height = Math.max(lowest, Math.min(keys.height, area.height - wanted));
    var room = area.height - height;
    if (full) {  // As large as the screen, with the password field in its middle.
        password.setMaximize(false, false);
        place(password, area.x, area.y, area.width, room);
    } else {
        place(password, area.x + (area.width - form.width) / 2,
              area.y + Math.max(0, room - form.height - 40), form.width, form.height);
    }
    place(keyboard, area.x + (area.width - keys.width) / 2, area.y + room, keys.width, height);
    workspace.activeWindow = password;
}

workspace.windowAdded.connect(function (window) {
    if (isPassword(window) || isKeyboard(window)) arrange();
    report(null);
});
workspace.windowRemoved.connect(report);
workspace.windowActivated.connect(function (window) {
    // A click on the keyboard must not take the keys away from the password field.
    var password = isKeyboard(window) ? topmost(isPassword) : null;
    if (password) workspace.activeWindow = password;
    report(null);
});
report(null);
""" % {
    "title": KEYBOARD_TITLE, "open": OPEN, "closed": CLOSED, "front": IN_FRONT,
    "service": SERVICE, "path": PATH, "interface": INTERFACE,
}


@pyqtClassInfo("D-Bus Interface", INTERFACE)
class _Receiver(QObject):
    """The only thing the script in KWin can call."""

    received = pyqtSignal(str)

    @pyqtSlot(str)
    def changed(self, state):
        if state in (CLOSED, OPEN, IN_FRONT):
            self.received.emit(state)


class PasswordWindowWatcher(QObject):
    """Tells whether a password window is open and in front."""

    changed = pyqtSignal(str)
    RETRIES = 5

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = CLOSED
        self._bus = None
        self._replies = []  # answers of KWin that are still to come
        self._script = None
        self._receiver = _Receiver(self)
        self._receiver.received.connect(self._received)

    def start(self):
        """Put the script into KWin. Without KWin nothing happens, and nothing else is affected."""
        if self._bus is not None:
            return
        try:
            from PyQt6.QtDBus import QDBusConnection
        except ImportError as error:
            log_info(f"Password windows are not noticed: {error}")
            return
        bus = QDBusConnection.sessionBus()
        if not bus.isConnected() or not bus.interface().isServiceRegistered("org.kde.KWin").value():
            log_info("Password windows are not noticed: KWin is not running.")
            return
        if not bus.registerService(SERVICE):
            log_warning("Password windows are not noticed: another Titans Shell is running.")
            return
        bus.registerObject(PATH, self._receiver, QDBusConnection.RegisterOption.ExportAllSlots)
        self._bus = bus
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", prefix="titans-password-windows-", suffix=".js", delete=False,
            ) as script:
                script.write(SCRIPT)
                self._script = Path(script.name)
        except OSError as error:
            self._fail(error)
            return
        self._load(self.RETRIES)

    def stop(self):
        """Take the script out of KWin again."""
        bus, self._bus = self._bus, None
        self._remove_file()
        if bus is not None:
            bus.send(self._message("/Scripting", "Scripting", "unloadScript", SCRIPT_NAME))
            bus.unregisterObject(PATH)
            bus.unregisterService(SERVICE)
        self._received(CLOSED)

    def _received(self, state):
        if state != self.state:
            self.state = state
            self.changed.emit(state)

    @staticmethod
    def _message(path, interface, method, *arguments):
        from PyQt6.QtDBus import QDBusMessage

        message = QDBusMessage.createMethodCall("org.kde.KWin", path, f"org.kde.kwin.{interface}", method)
        message.setArguments(list(arguments))
        return message

    def _call(self, message, answered):
        """Send a message to KWin; answered gets the first value of the answer, unless it failed."""
        from PyQt6.QtDBus import QDBusMessage, QDBusPendingCallWatcher, QDBusPendingReply

        reply = QDBusPendingCallWatcher(self._bus.asyncCall(message), self)
        self._replies.append(reply)

        def finished(_reply):
            self._replies.remove(reply)
            answer = QDBusPendingReply(reply).reply()
            reply.deleteLater()
            if self._bus is None:
                return
            if answer.type() == QDBusMessage.MessageType.ErrorMessage:
                self._fail(answer.errorMessage())
            else:
                answered(next(iter(answer.arguments()), None))

        reply.finished.connect(finished)

    def _load(self, tries):
        """Load the script in place of one that an earlier Titans left behind."""
        def loaded(number):
            if isinstance(number, int) and number >= 0:
                self._call(self._message(f"/Scripting/Script{number}", "Script", "run"), lambda _: self._remove_file())
            elif tries > 1:  # KWin has not finished removing the old one.
                QTimer.singleShot(200, lambda: self._bus is not None and self._load(tries - 1))
            else:
                self._fail("KWin did not load the script")

        self._call(
            self._message("/Scripting", "Scripting", "unloadScript", SCRIPT_NAME),
            lambda _: self._call(
                self._message("/Scripting", "Scripting", "loadScript", str(self._script), SCRIPT_NAME), loaded,
            ),
        )

    def _fail(self, error):
        log_warning(f"Password windows are not noticed: {error}")
        self.stop()

    def _remove_file(self):
        script, self._script = self._script, None
        if script is not None:
            try:
                script.unlink(missing_ok=True)
            except OSError as error:
                log_warning(f"Could not remove a temporary KWin script: {error}")
