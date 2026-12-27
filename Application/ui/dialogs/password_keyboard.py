from Application.core.password_windows import KEYBOARD_TITLE
from Application.ui.dialogs.on_screen_keyboard import OnScreenKeyboard

READY = "Type the password, then choose OK"
NOT_READY = "The password window is not in front. Open this keyboard again to go back to it."


class PasswordKeyboard(OnScreenKeyboard):
    """Types into the password window of another program.

    What is typed goes to that window only while it is in front. It is not kept,
    shown or logged. OK confirms and leaves the keyboard open, in case the
    password was wrong: it closes together with the password window.
    """

    cancel_text = "Cancel"
    done_text = "OK"

    def __init__(self, device, theme_color, appearance):
        super().__init__(None, KEYBOARD_TITLE, theme_color=theme_color, appearance=appearance, input_device=device)
        self.set_ready(False)

    def set_ready(self, ready):
        """Say whether the password window gets the keys now."""
        self.ready = ready
        self.heading.setText(READY if ready else NOT_READY)

    def set_phones(self, names):
        """Offer connected phones as another way to type."""
        self.phone_hint.setText(
            f"Or type on {' / '.join(names)}: open KDE Connect there, then Remote input." if names else ""
        )
        self.phone_hint.setVisible(bool(names))

    def insert(self, text):
        if self.ready:
            super().insert(text)
            self.current_text = ""

    def backspace(self):
        if self.ready:
            super().backspace()

    def finish(self):
        """Confirm the password."""
        if self.ready and self.input_error is None:
            self._send_input(self.input_device.handle_action, "select")

    def cancel(self):
        """Close the password window, and this keyboard."""
        if self.ready and self.input_error is None:
            self._send_input(self.input_device.handle_action, "back")
        self.reject()

    def keyPressEvent(self, event):
        """A real keyboard types into the password window itself, never through this one."""
        event.accept()
