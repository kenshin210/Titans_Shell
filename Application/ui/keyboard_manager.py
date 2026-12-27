from PyQt6.QtCore import QObject, Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication, QLineEdit

from Application.core import controller_inputs, kde_connect, modules
from Application.core.browser_controller import (
    VirtualKeyboard,
    is_wayland_session,
    wayland_virtual_input_guidance,
)
from Application.core.global_shortcut import GlobalShortcutListener
from Application.core.password_windows import CLOSED, IN_FRONT, PasswordWindowWatcher
from Application.ui.Settings.DebugLogging import log_error, record_debug_code
from Application.ui.dialogs.on_screen_keyboard import OnScreenKeyboard, focused_text_field
from Application.ui.dialogs.password_keyboard import PasswordKeyboard
from Application.ui.dialogs.themed_message_box import ThemedMessageBox

# Opens the keyboard by itself when a program asks for a password.
PASSWORD_KEYBOARD = "_password_keyboard"


class KeyboardManager(QObject):
    """Opens and closes the on-screen keyboard, in the shell and over a running app.

    The open keyboard and its error message are shell.shortcut_keyboard and
    shell.shortcut_keyboard_error: the controller and the app launcher use them too.
    """

    def __init__(self, shell):
        """Prepare for the given shell window."""
        super().__init__(shell)
        self.shell = shell
        self.password_windows = PasswordWindowWatcher(self)
        self.password_windows.changed.connect(self.password_window_changed)
        self._password_state = CLOSED

    def setup_on_screen_keyboard_shortcut(self):
        """Register the Ctrl+Alt+K shortcut, both inside the shell window and globally, to toggle the on-screen keyboard."""
        self.shell._on_screen_keyboard_shortcut = QShortcut(QKeySequence("Ctrl+Alt+K"), self.shell)
        self.shell._on_screen_keyboard_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self.shell._on_screen_keyboard_shortcut.activated.connect(self.toggle_shortcut_keyboard)
        self.shell.global_keyboard_shortcut_listener = GlobalShortcutListener("Ctrl+Alt+K", self.shell)
        self.shell.global_keyboard_shortcut_listener.shortcut_activated.connect(
            self.toggle_keyboard_from_global_shortcut
        )
        if modules.is_active(self.shell.config, "global_shortcuts"):
            self.shell.global_keyboard_shortcut_listener.start()

    def toggle_keyboard_from_global_shortcut(self):
        """Toggle the on-screen keyboard from the global shortcut only when the shell itself is not the active window."""
        if QApplication.applicationState() != Qt.ApplicationState.ApplicationActive:
            self.toggle_shortcut_keyboard()

    def reopen_shortcut_keyboard(self):
        """Open the on-screen keyboard from the controller. One that is open already,
        and may be hidden behind an app, is replaced by a new one on top; what was
        typed stays, and cancelling still brings back the text from before.
        """
        if not self._may_open():
            return
        old = self.shell.shortcut_keyboard
        if isinstance(old, PasswordKeyboard):
            old.reject()
            self._open(None)
            return
        if old is not None:
            field, first_text = old.target_field, old.initial_text
            if self._password_state != CLOSED:
                field = None
            old.finish()
            self._open(field)
            if field is not None and self.shell.shortcut_keyboard is not None:
                self.shell.shortcut_keyboard.initial_text = first_text
            return
        modal = QApplication.activeModalWidget()
        if isinstance(modal, OnScreenKeyboard) and self._password_state == CLOSED:
            modal.raise_()  # Opened by selecting a text field, and waiting for its text.
            return
        self.toggle_shortcut_keyboard()

    def setup_password_windows(self):
        """Watch for password windows while the keyboard module is on."""
        if modules.is_active(self.shell.config, "on_screen_keyboard"):
            self.password_windows.start()
        else:
            self.password_windows.stop()

    def password_window_changed(self, state):
        """Open the password keyboard with a password window, and close it again with it."""
        appeared = self._password_state == CLOSED
        self._password_state = state
        keyboard = self.shell.shortcut_keyboard
        if isinstance(keyboard, PasswordKeyboard):
            if state == CLOSED:
                keyboard.reject()
            else:
                keyboard.set_ready(state == IN_FRONT)
        elif state != CLOSED and appeared and self._password_keyboard_wanted():
            self._open(None)

    def _password_keyboard_wanted(self):
        """Return whether Titans, or an app started from it, is what the user is looking at."""
        in_use = self.shell.shell_sleeping or (self.shell.isVisible() and not self.shell.isMinimized())
        return in_use and self._may_open() and self.shell.config.get(PASSWORD_KEYBOARD, True)

    def _show_phones(self, keyboard):
        """Name the connected phones that can type for this PC."""
        def found(names):
            if self.shell.shortcut_keyboard is keyboard and not isinstance(names, Exception):
                keyboard.set_phones(names)

        if modules.is_active(self.shell.config, "kde_connect"):
            self.shell.run_async(kde_connect.typing_devices, found)

    def _may_open(self):
        """Return whether the shortcut may do anything now."""
        return (
            not self.shell.controller_router.capturing()
            and modules.is_active(self.shell.config, "on_screen_keyboard")
        )

    def toggle_shortcut_keyboard(self):
        """Toggle the on-screen keyboard: close it if open, otherwise open it for
        the focused text field, or with a virtual input device when an external
        application is in the foreground.
        """
        if not self._may_open():
            return
        if self.shell.shortcut_keyboard_error is not None:
            self.shell.shortcut_keyboard_error.accept()
            return
        if self.shell.shortcut_keyboard is not None:
            self.shell.shortcut_keyboard.reject()
            return
        external = (
            self.shell.shell_sleeping or self.shell.isHidden() or QApplication.activeWindow() is None
            or self._password_state != CLOSED
        )
        field = None if external else focused_text_field()
        if field is None and not external:
            buttons = [controller_inputs.describe_input(name) for name in controller_inputs.inputs_for("keyboard")]
            self.shell.show_error_overlay(
                "On-screen Keyboard",
                f"Select a text field first, then press {' or '.join(['Ctrl+Alt+K', *buttons])}.",
            )
            return
        self._open(field)

    def _open(self, field):
        """Open the keyboard for a text field of Titans, or for another app when there is none.

        With a password window open, the keyboard is the one that types only there.
        """
        external = field is None
        password = external and self._password_state != CLOSED
        previous = self.shell.shortcut_keyboard
        if previous is not None:
            previous.finish()  # A password window came while a text was being typed; the text stays.
        device = None
        owned_device = False
        if external:
            # The app that owns the shared device can end before the password was typed.
            device = None if password else self.shell.browser_controller
            if device is None:
                try:
                    device = VirtualKeyboard()
                    owned_device = True
                except Exception as error:
                    log_error(f"Could not enable external on-screen keyboard: {error}")
                    message = (
                        "External text entry requires python-evdev and write access "
                        f"to /dev/uinput:\n{error}"
                    )
                    if is_wayland_session():
                        self.show_wayland_virtual_input_error(message)
                    else:
                        self.show_shortcut_keyboard_error(message)
                    return
            if password:
                dialog = PasswordKeyboard(device, self.shell.get_theme_color(), self.shell.config)
                dialog.set_ready(self._password_state == IN_FRONT)
            else:
                dialog = OnScreenKeyboard(
                    None, "Type in active application", theme_color=self.shell.get_theme_color(),
                    appearance=self.shell.config,
                    input_device=device,
                )
        else:
            dialog = OnScreenKeyboard(
                field.window(), field.placeholderText() or "Enter text", field.text(),
                field.echoMode() != QLineEdit.EchoMode.Normal, theme_color=self.shell.get_theme_color(),
                appearance=self.shell.config,
                target_field=field,
            )
        self.shell.shortcut_keyboard = dialog
        dialog.input_failed.connect(
            lambda error: self.handle_shortcut_keyboard_input_failure(dialog, device, error)
        )
        dialog.finished.connect(
            lambda _result: self.finish_shortcut_keyboard(dialog, device, owned_device)
        )
        if external:
            dialog.show_without_focus()
            if password:
                self.shell.update_controller_capture()
                self._show_phones(dialog)
        else:
            dialog.open()

    def finish_shortcut_keyboard(self, dialog, device, owned_device):
        """Clear keyboard state and release the owned virtual input device once the on-screen keyboard dialog closes."""
        if self.shell.shortcut_keyboard is not dialog:
            return
        self.shell.shortcut_keyboard = None
        if owned_device:
            device.close()
        dialog.deleteLater()
        self.shell.update_controller_capture()

    def handle_shortcut_keyboard_input_failure(self, dialog, device, error):
        """Close the on-screen keyboard after an input failure and surface the error with platform-appropriate guidance."""
        if self.shell.shortcut_keyboard is dialog:
            dialog.reject()
        if isinstance(error, OSError) and device is self.shell.browser_controller:
            self.shell.disable_browser_controller(error)
        else:
            log_error(f"External keyboard input failed: {error}")
            if is_wayland_session():
                self.show_wayland_virtual_input_error(str(error))
            else:
                self.show_shortcut_keyboard_error(str(error))

    def show_shortcut_keyboard_error(self, message):
        """Show a frameless, always-on-top OK dialog describing an on-screen keyboard failure."""
        dialog = ThemedMessageBox(None, title="On-screen Keyboard", message=message, theme_color=self.shell.get_theme_color())
        dialog.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        dialog.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        dialog.no_btn.hide()
        dialog.yes_btn.setText("OK")
        self.shell.shortcut_keyboard_error = dialog

        def closed(_result):
            """Forget the error dialog and schedule it for deletion once dismissed."""
            self.shell.shortcut_keyboard_error = None
            dialog.deleteLater()

        dialog.finished.connect(closed)
        dialog.show()

    def show_wayland_virtual_input_error(self, message):
        """Record a debug code and show Wayland-specific guidance when virtual input fails under Wayland."""
        if not is_wayland_session():
            self.show_shortcut_keyboard_error(message)
            return
        record_debug_code(
            "WAYLAND-UINPUT-001",
            "Wayland Input",
            "Virtual input failed on Wayland",
            str(message),
        )
        self.show_shortcut_keyboard_error(wayland_virtual_input_guidance(message))
