"""Translate controller input into virtual keyboard and mouse events."""

import os


def wayland_virtual_input_guidance(error):
    """Explain a virtual input failure without changing desktop permissions."""
    if not is_wayland_session():
        return str(error)
    return (
        f"{error}\n\n"
        "Debug code: WAYLAND-UINPUT-001\n"
        "Check that python-evdev is installed for the shell and that your "
        "user can write to /dev/uinput. No change to Wayland or KDE key-reading "
        "permissions is required."
    )


def is_wayland_session():
    """Detect whether the shell is running inside a Wayland session."""
    return (
        os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
        or bool(os.environ.get("WAYLAND_DISPLAY"))
    )


class VirtualKeyboard:
    def __init__(self):
        """Create a uinput virtual keyboard with navigation and text key maps.

        Builds the shell action -> key table and a printable character ->
        (key, shift) table, then opens the uinput device; raises OSError when
        /dev/uinput is not writable.
        """
        from evdev import UInput, UInputError, ecodes

        self.ecodes = ecodes
        self.keys = {
            "up": ecodes.KEY_UP,
            "down": ecodes.KEY_DOWN,
            "left": ecodes.KEY_LEFT,
            "right": ecodes.KEY_RIGHT,
            "select": ecodes.KEY_ENTER,
            "back": ecodes.KEY_ESC,
            "next_tab": ecodes.KEY_TAB,
            "previous_tab": ecodes.KEY_TAB,
        }
        self.text_keys = {
            **{char: (getattr(ecodes, f"KEY_{char.upper()}"), False) for char in "abcdefghijklmnopqrstuvwxyz0123456789"},
            " ": (ecodes.KEY_SPACE, False),
        }
        for key_name, normal, shifted in (
            ("APOSTROPHE", "'", '"'), ("COMMA", ",", "<"), ("DOT", ".", ">"),
            ("MINUS", "-", "_"), ("SLASH", "/", "?"), ("SEMICOLON", ";", ":"),
            ("EQUAL", "=", "+"), ("BACKSLASH", "\\", "|"), ("GRAVE", "`", "~"),
            ("LEFTBRACE", "[", "{"), ("RIGHTBRACE", "]", "}"),
        ):
            key = getattr(ecodes, f"KEY_{key_name}")
            self.text_keys[normal] = (key, False)
            self.text_keys[shifted] = (key, True)
        for char, digit in zip("!@#$%^&*()", "1234567890"):
            self.text_keys[char] = (getattr(ecodes, f"KEY_{digit}"), True)
        self.text_keys.update({char.upper(): (key, True) for char, (key, _) in list(self.text_keys.items())
                               if char in "abcdefghijklmnopqrstuvwxyz"})
        try:
            self.device = UInput(
                {ecodes.EV_KEY: list({*self.keys.values(), ecodes.KEY_LEFTSHIFT, ecodes.KEY_LEFTALT,
                                      ecodes.KEY_BACKSPACE,
                                      *(key for key, _ in self.text_keys.values())})},
                name="Titans Shell virtual keyboard",
            )
        except UInputError as error:
            raise OSError(str(error)) from error

    def handle_action(self, action):
        """Press and release the key bound to a shell navigation action,
        holding Shift for previous_tab."""
        key = self.keys.get(action)
        if key is None:
            return
        shift = action == "previous_tab"
        if shift:
            self.device.write(self.ecodes.EV_KEY, self.ecodes.KEY_LEFTSHIFT, 1)
        self.device.write(self.ecodes.EV_KEY, key, 1)
        self.device.syn()
        self.device.write(self.ecodes.EV_KEY, key, 0)
        if shift:
            self.device.write(self.ecodes.EV_KEY, self.ecodes.KEY_LEFTSHIFT, 0)
        self.device.syn()

    def type_text(self, text):
        """Type text into the focused application via key presses, raising
        ValueError if any character has no key mapping."""
        unsupported = next((character for character in text if character not in self.text_keys), None)
        if unsupported is not None:
            raise ValueError(f"Cannot type character {unsupported!r} in the active application.")
        for character in text:
            key, shift = self.text_keys[character]
            if shift:
                self.device.write(self.ecodes.EV_KEY, self.ecodes.KEY_LEFTSHIFT, 1)
            self.device.write(self.ecodes.EV_KEY, key, 1)
            self.device.syn()
            self.device.write(self.ecodes.EV_KEY, key, 0)
            if shift:
                self.device.write(self.ecodes.EV_KEY, self.ecodes.KEY_LEFTSHIFT, 0)
            self.device.syn()

    def backspace(self):
        """Press and release Backspace to delete one character."""
        key = self.ecodes.KEY_BACKSPACE
        self.device.write(self.ecodes.EV_KEY, key, 1)
        self.device.syn()
        self.device.write(self.ecodes.EV_KEY, key, 0)
        self.device.syn()

    def browser_back(self):
        """Send Alt+Left to navigate the browser back one page."""
        self.device.write(self.ecodes.EV_KEY, self.ecodes.KEY_LEFTALT, 1)
        self.device.write(self.ecodes.EV_KEY, self.ecodes.KEY_LEFT, 1)
        self.device.syn()
        self.device.write(self.ecodes.EV_KEY, self.ecodes.KEY_LEFT, 0)
        self.device.write(self.ecodes.EV_KEY, self.ecodes.KEY_LEFTALT, 0)
        self.device.syn()

    def close(self):
        """Release the virtual keyboard uinput device."""
        self.device.close()


class BrowserController(VirtualKeyboard):
    dead_zone = 0.18  # stick movement that is ignored, as a part of the whole

    def __init__(self):
        """Add a uinput virtual mouse to the virtual keyboard, closing the
        keyboard again if the mouse device cannot be created."""
        from evdev import UInput, UInputError

        super().__init__()
        try:
            self.mouse = UInput(
                {
                    self.ecodes.EV_KEY: [self.ecodes.BTN_LEFT, self.ecodes.BTN_RIGHT],
                    self.ecodes.EV_REL: [self.ecodes.REL_X, self.ecodes.REL_Y],
                },
                name="Titans Shell browser mouse",
            )
        except (OSError, UInputError) as error:
            self.device.close()
            raise OSError(str(error)) from error
        self.mouse_buttons = {self.ecodes.BTN_LEFT: False, self.ecodes.BTN_RIGHT: False}
        self.mouse_remainder = [0.0, 0.0]

    def handle_pointer(self, x, y, left_trigger, right_trigger, sensitivity=18):
        """Turn stick and trigger values into mouse movement and clicks.

        Applies a deadzone with a squared acceleration curve, carries
        fractional pixels between calls, and maps the triggers to left/right
        buttons with press/release hysteresis.
        """
        try:
            sensitivity = max(1.0, min(40.0, float(sensitivity)))
        except (TypeError, ValueError):
            sensitivity = 18.0
        changed = False
        for index, (value, axis) in enumerate(((x, self.ecodes.REL_X), (y, self.ecodes.REL_Y))):
            magnitude = max(0.0, (abs(value) - self.dead_zone) / (1 - self.dead_zone))
            movement = (1 if value >= 0 else -1) * magnitude * magnitude * sensitivity
            self.mouse_remainder[index] += movement
            pixels = int(self.mouse_remainder[index])
            self.mouse_remainder[index] -= pixels
            if pixels:
                self.mouse.write(self.ecodes.EV_REL, axis, pixels)
                changed = True

        for button, value in (
            (self.ecodes.BTN_LEFT, right_trigger),
            (self.ecodes.BTN_RIGHT, left_trigger),
        ):
            pressed = value >= (0.4 if self.mouse_buttons[button] else 0.5)
            if pressed != self.mouse_buttons[button]:
                self.mouse.write(self.ecodes.EV_KEY, button, int(pressed))
                self.mouse_buttons[button] = pressed
                changed = True
        if changed:
            self.mouse.syn()

    def close(self):
        """Release the virtual mouse, then the virtual keyboard."""
        self.mouse.close()
        super().close()
