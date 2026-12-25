from PyQt6.QtCore import QObject, Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication, QLineEdit

from Application.core import modules
from Application.core.browser_controller import (
    VirtualKeyboard,
    is_wayland_session,
    wayland_virtual_input_guidance,
)
from Application.core.global_shortcut import GlobalShortcutListener
from Application.ui.Settings.DebugLogging import log_error, record_debug_code
from Application.ui.dialogs.on_screen_keyboard import OnScreenKeyboard, focused_text_field
from Application.ui.dialogs.themed_message_box import ThemedMessageBox


class KeyboardManager(QObject):
    """Opens and closes the on-screen keyboard, in the shell and over a running app.

    The open keyboard and its error message are shell.shortcut_keyboard and
    shell.shortcut_keyboard_error: the controller and the app launcher use them too.
    """

    def __init__(self, shell):
        """Prepare for the given shell window."""
        super().__init__(shell)
        self.shell = shell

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

    def toggle_shortcut_keyboard(self):
        """Toggle the on-screen keyboard: close it if open, otherwise open it for
        the focused text field, or with a virtual input device when an external
        application is in the foreground.
        """
        if self.shell.controller_capture_active or not modules.is_active(self.shell.config, "on_screen_keyboard"):
            return
        if self.shell.shortcut_keyboard_error is not None:
            self.shell.shortcut_keyboard_error.accept()
            return
        if self.shell.shortcut_keyboard is not None:
            self.shell.shortcut_keyboard.reject()
            return
        external = self.shell.shell_sleeping or self.shell.isHidden() or QApplication.activeWindow() is None
        field = None if external else focused_text_field()
        device = None
        owned_device = False
        if external:
            device = self.shell.browser_controller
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
            dialog = OnScreenKeyboard(
                None, "Type in active application", theme_color=self.shell.get_theme_color(),
                appearance=self.shell.config,
                input_device=device,
            )
        else:
            if field is None:
                self.shell.show_error_overlay(
                    "On-screen Keyboard",
                    "Select a text field first, then press Ctrl+Alt+K or Xbox + B.",
                )
                return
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
