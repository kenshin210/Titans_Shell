"""Settings page for everything about the controller, and the look of the on-screen keyboard."""

import json
import re
from pathlib import Path

from PyQt6.QtCore import QTimer, pyqtSlot
from PyQt6.QtGui import QColor, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton,
)

from Application.core import controller, controller_inputs, overlay_button
from Application.core.config import DEFAULT_CONTROLLER_BINDINGS
from Application.core.controller_inputs import (
    ACTIONS, CHORD_ACTIONS, ESSENTIAL, PROFILE_VERSION, RESERVED_BUTTONS, describe_input, describe_inputs,
)
from Application.ui.Settings.OverlaySettings import SavingPage, add_choice, add_slider, show_choice
from Application.ui.dialogs.file_picker import ControllerFileDialog
from Application.ui.dialogs.on_screen_keyboard import OnScreenKeyboard, _keyboard_color
from Application.ui.keyboard_manager import PASSWORD_KEYBOARD

DEFAULT_PROFILE = "Xbox Controller.json"
# Without a press the assignment ends, so a missing controller cannot block the page.
CAPTURE_MS = 8000
KEYBOARD_COLOURS = (
    ("Background", "_keyboard_background_color", "#141414"),
    ("Keys", "_keyboard_key_color", "#30343c"),
    ("Special keys", "_keyboard_special_key_color", "#464c56"),
    ("Key text", "_keyboard_key_text_color", "#ffffff"),
)
KEYBOARD_OPACITY = controller_inputs.NumberSetting(
    "_keyboard_background_opacity", "Background opacity", 96, (0, 100), 1, "%"
)
DEFAULT_STYLE = "color: #999999; font-size: 13px; border: none;"


class ControllerSettingsWidget(SavingPage):
    """Every button, stick and cursor setting, each with its default next to it."""

    def __init__(self, shell):
        """Build the page and show the profile that is in use."""
        super().__init__(
            shell, "Controller",
            "Change what each button does. Every change is saved and works straight away. "
            "Button names are those of an Xbox controller.",
        )
        self.profile_data = {}
        self.binding_labels = {}
        self.bind_buttons = {}
        self._capture = None  # (action, replace) while waiting for a button
        self._held = []       # buttons held while a pair is being assigned
        self._capture_timer = QTimer(self)
        self._capture_timer.setSingleShot(True)
        self._capture_timer.setInterval(CAPTURE_MS)
        self._capture_timer.timeout.connect(lambda: self.stop_capture("No button was pressed. Nothing changed."))
        self._build_buttons()
        self._build_control_centre()
        self._build_sticks()
        self._build_closing()
        self._build_cursor()
        self._build_passwords()
        self._build_keyboard_look()
        self.content.addStretch()
        self.refresh_profiles()

    # ------------------------------------------------------------- building
    def _build_buttons(self):
        """Add the profile choice and one row per action."""
        self.add_section("Buttons")
        self.add_hint(
            "Change replaces the buttons of a row, Add gives it one more. A button does one thing: "
            "when you use it here, it is taken from the other row."
        )
        self.profile_combo = QComboBox()
        self.profile_combo.setAccessibleName("Controller profile")
        self.profile_combo.currentIndexChanged.connect(self.choose_profile)
        add_profile = QPushButton("New Profile")
        add_profile.clicked.connect(self.add_profile)
        row = QHBoxLayout()
        row.addWidget(QLabel("Profile:"))
        row.addWidget(self.profile_combo, stretch=1)
        row.addWidget(add_profile)
        self.content.addLayout(row)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        for number, (action, title) in enumerate(ACTIONS.items()):
            text = QLabel()
            text.setWordWrap(True)
            grid.addWidget(QLabel(f"{title}:"), number, 0)
            grid.addWidget(text, number, 1)
            self.binding_labels[action] = text
            buttons = [
                ("Change", lambda _checked=False, name=action: self.capture_binding(name, True)),
                ("Add", lambda _checked=False, name=action: self.capture_binding(name, False)),
                ("Default", lambda _checked=False, name=action: self.default_binding(name)),
            ]
            if action not in ESSENTIAL:
                buttons.append(("Clear", lambda _checked=False, name=action: self.clear_binding(name)))
            for column, (caption, pressed) in enumerate(buttons, 2):
                button = QPushButton(caption)
                button.setAccessibleName(f"{caption}: {title}")
                button.clicked.connect(pressed)
                grid.addWidget(button, number, column)
                if caption == "Change":
                    self.bind_buttons[action] = button
        self.content.addLayout(grid)
        self.status_label = self.add_hint("")
        everything = QPushButton("Set All Buttons to Default")
        everything.clicked.connect(self.default_all_bindings)
        self._add_buttons(everything)

    def _build_control_centre(self):
        """Add the choice of the button that opens the Control Centre."""
        form = self.add_section("Control Centre Button")
        self.button_choice = add_choice(
            form, "Opens the Control Centre",
            [("Automatic (Xbox button, or View + Menu when it is in use)", overlay_button.AUTOMATIC),
             ("Xbox button", overlay_button.XBOX),
             ("Hold View + Menu", overlay_button.VIEW_MENU), ("Off", overlay_button.OFF)],
            self.shell.config.get("_control_centre_button", overlay_button.AUTOMATIC), self._set_button,
        )
        self.add_hint(
            "Default: Automatic. Press the button briefly; holding the Xbox button does nothing. Pressing it "
            "while the menu is open opens a new one. Back closes the menu."
        )

    def _set_button(self, mode):
        """Apply another Control Centre button."""
        self.save("_control_centre_button", mode)
        self.shell.setup_overlay_button()

    def _build_sticks(self):
        """Add how the stick moves through the menus."""
        settings = (
            controller_inputs.STICK_DISTANCE, controller_inputs.REPEAT_DELAY, controller_inputs.REPEAT_INTERVAL,
        )
        form = self.add_section("Moving with the Stick")
        self._add_numbers(form, settings)

    def _build_closing(self):
        """Add how holding Back closes an app."""
        form = self.add_section("Closing Apps")
        self._add_check(form, "Hold Back to close an app", controller_inputs.BACK_HOLD, True)
        self._add_numbers(form, (controller_inputs.BACK_HOLD_TIME,))
        self.add_hint(
            "This, and the button for “Close the running app”, only work for apps that have "
            "“Controller can close this app” ticked where you edit the app."
        )

    def _build_cursor(self):
        """Add the mouse cursor that websites and other apps get."""
        form = self.add_section("Cursor in Apps and Websites")
        self._add_numbers(form, (controller_inputs.CURSOR_SPEED, controller_inputs.CURSOR_DEAD_ZONE))
        self._add_check(form, "Click with the left trigger instead of the right", controller_inputs.SWAP_TRIGGERS, False)
        self.add_hint("The right stick moves the cursor. The other trigger is the right mouse button.")

    def _build_passwords(self):
        """Add whether the on-screen keyboard comes with password windows."""
        form = self.add_section("Passwords")
        self._add_check(form, "Open the on-screen keyboard when a password is asked for", PASSWORD_KEYBOARD, True)
        self.add_hint(
            "Works while Titans, or an app started from it, is in use on KDE. OK confirms the password and "
            "Back cancels it. A phone paired in KDE Connect can type it too, with Remote input. Titans never "
            "keeps a password."
        )

    def _build_keyboard_look(self):
        """Add the colours, picture and opacity of the on-screen keyboard."""
        form = self.add_section("On-screen Keyboard Look")
        self.colour_swatches = {}
        for title, key, default in KEYBOARD_COLOURS:
            swatch = QLabel()
            swatch.setFixedSize(48, 28)
            self.colour_swatches[key] = swatch
            self._show_colour(key, default)
            choose = QPushButton("Choose Color")
            choose.clicked.connect(lambda _checked=False, k=key, d=default: self.choose_colour(k, d))
            reset = QPushButton("Default")
            reset.clicked.connect(lambda _checked=False, k=key, d=default: self.set_colour(k, d, d))
            row = QHBoxLayout()
            row.setSpacing(12)
            for widget in (choose, swatch, reset, self._default_label(default)):
                row.addWidget(widget)
            row.addStretch()
            form.addRow(f"{title}:", row)
        self.keyboard_image_label = QLabel()
        self.keyboard_image_label.setWordWrap(True)
        self._show_image()
        choose = QPushButton("Choose Image")
        choose.clicked.connect(self.choose_keyboard_image)
        remove = QPushButton("Remove Image")
        remove.clicked.connect(lambda: self.set_keyboard_image(""))
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(choose)
        row.addWidget(remove)
        row.addWidget(self.keyboard_image_label, stretch=1)
        row.addWidget(self._default_label("no image"))
        form.addRow("Background image:", row)
        self._add_numbers(form, (KEYBOARD_OPACITY,))

    @staticmethod
    def _default_label(text):
        """Return a grey note with the default of a setting."""
        label = QLabel(f"Default: {text}")
        label.setStyleSheet(DEFAULT_STYLE)
        return label

    def _add_buttons(self, *buttons):
        """Add buttons at the left of a row."""
        row = QHBoxLayout()
        for button in buttons:
            row.addWidget(button)
        row.addStretch()
        self.content.addLayout(row)

    def _add_numbers(self, form, settings):
        """Add a slider with a Default button for each number setting."""
        for setting in settings:
            slider = add_slider(
                form, setting.label, setting.read(self.shell.config), setting.limits, setting.step,
                lambda value, key=setting.key: self._set_number(key, value), setting.suffix,
            )
            row = form.itemAt(form.rowCount() - 1, form.ItemRole.FieldRole).layout()
            reset = QPushButton("Default")
            reset.setAccessibleName(f"Default: {setting.label}")
            reset.clicked.connect(lambda _checked=False, s=slider, value=setting.default: s.setValue(value))
            row.addWidget(self._default_label(f"{setting.default}{setting.suffix}"))
            row.addWidget(reset)

    def _set_number(self, key, value):
        """Keep a slider's value and use it at once."""
        self.save(key, value)
        self.shell.controller_router.apply_settings()

    def _add_check(self, form, text, key, default):
        """Add an on/off setting."""
        box = QCheckBox(text)
        box.setChecked(bool(self.shell.config.get(key, default)))
        box.toggled.connect(lambda checked: self.save(key, checked))
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(box)
        row.addWidget(self._default_label("on" if default else "off"))
        row.addStretch()
        form.addRow(row)
        return box

    # ------------------------------------------------------------- profiles
    def refresh_profiles(self, selected=None):
        """List the stored profiles and show the given one, or the one in use."""
        folder = controller.CONTROLLER_INPUTS_DIR
        folder.mkdir(parents=True, exist_ok=True)
        paths = sorted(folder.glob("*.json"))
        if not paths:
            controller.save_controller_profile(
                folder / DEFAULT_PROFILE, controller_inputs.new_profile(Path(DEFAULT_PROFILE).stem)
            )
            paths = [folder / DEFAULT_PROFILE]
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        for path in paths:
            profile = self._read_profile(path)
            self.profile_combo.addItem(str(profile.get("name") or path.stem), str(path))
        wanted = Path(selected or self.shell.config.get("_controller_profile") or DEFAULT_PROFILE).name
        self.profile_combo.setCurrentIndex(
            next((index for index, path in enumerate(paths) if path.name == wanted), 0)
        )
        self.profile_combo.blockSignals(False)
        self.load_selected_profile()

    @staticmethod
    def _read_profile(path):
        """Return a stored profile, or an empty one when it cannot be read."""
        try:
            with open(path, encoding="utf-8") as profile_file:
                profile = json.load(profile_file)
        except (OSError, ValueError):
            profile = None
        return profile if isinstance(profile, dict) else {"name": Path(path).stem}

    def load_selected_profile(self):
        """Show the buttons of the selected profile."""
        self.stop_capture()
        path = self.profile_combo.currentData()
        if path:
            self.profile_data = self._read_profile(path)
            self.profile_data["bindings"] = controller_inputs.profile_bindings(self.profile_data)
            self.profile_data["version"] = PROFILE_VERSION
        self.update_binding_labels()

    def choose_profile(self, _index=None):
        """Show another profile and use it from now on."""
        self.load_selected_profile()
        self._use_profile()
        self.status_label.setText(f"Now using “{self.profile_combo.currentText()}”.")

    def _use_profile(self):
        """Make the shell work with the selected profile as it is stored."""
        self.shell.config["_controller_profile"] = Path(self.profile_combo.currentData()).name
        self.shell.save_config_file()
        self.shell.reload_controller_profile()

    def add_profile(self):
        """Ask for a name and start a new profile with the default buttons."""
        name, accepted = OnScreenKeyboard.get_text(self, "Add Controller Profile - enter a profile name")
        if not accepted or not name.strip():
            return
        safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_")
        if not safe_name:
            self.shell.show_error_overlay("Invalid name", "Enter a profile name containing letters or numbers.")
            return
        path = controller.CONTROLLER_INPUTS_DIR / f"{safe_name}.json"
        if path.exists():
            self.shell.show_error_overlay("Profile exists", "A profile with that name already exists.")
            return
        try:
            controller.save_controller_profile(path, controller_inputs.new_profile(name.strip()))
        except OSError as error:
            self.shell.show_error_overlay("Save failed", f"Could not save controller profile: {error}")
            return
        self.refresh_profiles(path.name)
        self.choose_profile()

    def save_profile(self, message=""):
        """Store the buttons as shown and use them at once."""
        self.update_binding_labels()
        try:
            controller.save_controller_profile(Path(self.profile_combo.currentData()), self.profile_data)
        except OSError as error:
            self.status_label.setText(f"Could not save: {error}")
            self.shell.show_error_overlay("Save failed", f"Could not save controller profile: {error}")
            self.load_selected_profile()
            return
        self._use_profile()
        self.status_label.setText(f"Saved. {message}".strip())

    # -------------------------------------------------------------- buttons
    def update_binding_labels(self):
        """Show the buttons of each action with their defaults."""
        for action, label in self.binding_labels.items():
            now = describe_inputs(self.profile_data.get("bindings", {}).get(action, []))
            default = describe_inputs(DEFAULT_CONTROLLER_BINDINGS[action])
            label.setText(
                f'<span style="color:#FFFFFF; font-size:15px; font-weight:bold;">{now}</span><br>'
                f'<span style="color:#999999; font-size:13px;">Default: {default}</span>'
            )

    def capture_binding(self, action, replace=True):
        """Wait for the button, or pair of buttons, that an action gets; pressing
        Change again cancels."""
        if self._capture is not None:
            self.stop_capture("Nothing changed.")
            return
        thread = getattr(self.shell, "controller_thread", None)
        if thread is None:
            self.shell.show_error_overlay(
                "Controller unavailable", "Install pygame-ce and connect a controller before binding inputs."
            )
            return
        self.shell.controller_capture_active = True
        self._capture, self._held = (action, replace), []
        self.bind_buttons[action].setText("Cancel")
        if action in CHORD_ACTIONS:
            thread.raw_button.connect(self.handle_captured_button)
            text = "Hold one button and press a second one…"
        else:
            thread.raw_input.connect(self.handle_captured_input)
            text = "Press a button, D-pad direction or trigger, or move a stick…"
        self.binding_labels[action].setText(f'<span style="color:#FFFFFF; font-size:15px;">{text}</span>')
        self.status_label.setText(f"{ACTIONS[action]}: {text}")
        self._capture_timer.start()

    @pyqtSlot(str)
    def handle_captured_input(self, name):
        """Give the pressed button to the action that waits for it."""
        if self._capture is not None:
            self._assign(name)

    @pyqtSlot(int, bool)
    def handle_captured_button(self, button, pressed):
        """Collect two buttons that are held together."""
        name = f"button:{button}"
        if self._capture is None:
            return
        if not pressed:
            if name in self._held:
                self._held.remove(name)
            return
        if name not in self._held:
            self._held.append(name)
        if len(self._held) < 2:
            return
        pair = self._held[:2]
        if set(pair) == RESERVED_BUTTONS:
            self._held = []
            self.status_label.setText("View + Menu can open the Control Centre. Choose another pair.")
            return
        self._assign("+".join(pair))

    def _assign(self, name):
        """End the capture and store its result."""
        action, replace = self._capture
        self.stop_capture()
        changed, message = controller_inputs.assign(self.profile_data["bindings"], action, name, replace)
        if changed:
            self.save_profile(f"{ACTIONS[action]}: {describe_input(name)}. {message}")
        else:
            self.status_label.setText(message)

    def stop_capture(self, message=""):
        """Stop waiting for a button and let the controller work again."""
        if self._capture is None:
            return
        action, _replace = self._capture
        self._capture, self._held = None, []
        self._capture_timer.stop()
        thread = getattr(self.shell, "controller_thread", None)
        if thread is not None:
            for signal, slot in ((thread.raw_input, self.handle_captured_input),
                                 (thread.raw_button, self.handle_captured_button)):
                try:
                    signal.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass
        self.shell.controller_router.end_capture()
        self.bind_buttons[action].setText("Change")
        self.update_binding_labels()
        self.status_label.setText(message)

    def showEvent(self, event):
        """Show the Control Centre button chosen on the Overlays page since."""
        show_choice(self.button_choice, self.shell.config.get("_control_centre_button", overlay_button.AUTOMATIC))
        super().showEvent(event)

    def hideEvent(self, event):
        """Do not keep the controller when the page goes away while it waits for a button."""
        self.stop_capture()
        super().hideEvent(event)

    def clear_binding(self, action):
        """Take every button from an action."""
        self.stop_capture()
        self.profile_data["bindings"][action] = []
        self.save_profile(f"{ACTIONS[action]}: Not assigned.")

    def default_binding(self, action):
        """Give an action its default buttons."""
        self.stop_capture()
        controller_inputs.reset_action(self.profile_data["bindings"], action)
        self.save_profile(f"{ACTIONS[action]}: {describe_inputs(DEFAULT_CONTROLLER_BINDINGS[action])}.")

    def default_all_bindings(self):
        """Give every action its default buttons."""
        self.stop_capture()
        self.profile_data["bindings"] = controller_inputs.new_profile("")["bindings"]
        self.save_profile("All buttons are back to default.")

    # -------------------------------------------------------- keyboard look
    def _show_colour(self, key, default):
        """Paint the sample of a keyboard colour."""
        colour = _keyboard_color(self.shell.config, key, default)
        self.colour_swatches[key].setStyleSheet(
            f"background-color: {colour.name()}; border: 1px solid rgba(255, 255, 255, 80); border-radius: 4px;"
        )

    def choose_colour(self, key, default):
        """Let the user pick a keyboard colour."""
        colour = QColorDialog.getColor(_keyboard_color(self.shell.config, key, default), self, "Keyboard Color")
        if colour.isValid():
            self.set_colour(key, colour.name(), default)

    def set_colour(self, key, value, default):
        """Keep a keyboard colour."""
        self.save(key, QColor(value).name())
        self._show_colour(key, default)

    def _show_image(self):
        """Show the name of the keyboard's background picture."""
        path = self.shell.config.get("_keyboard_background_image", "")
        if not isinstance(path, str):
            self.keyboard_image_label.setText("Invalid image setting")
            return
        self.keyboard_image_label.setText(Path(path).name if path else "No image")
        self.keyboard_image_label.setToolTip(path)

    def choose_keyboard_image(self):
        """Let the user pick a background picture that can be read."""
        path, _ = ControllerFileDialog.get_open_file_name(
            self, "Select Keyboard Background", str(Path.home()),
            "Images (*.png *.jpg *.jpeg *.bmp *.webp);;All Files (*)",
        )
        if not path:
            return
        if QPixmap(path).isNull():
            self.shell.show_error_overlay("Invalid image", "Could not read the selected image.")
            return
        self.set_keyboard_image(path)

    def set_keyboard_image(self, path):
        """Keep the background picture; an empty path removes it."""
        self.save("_keyboard_background_image", path)
        self._show_image()
