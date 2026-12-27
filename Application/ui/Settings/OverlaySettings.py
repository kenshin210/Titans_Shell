"""Settings tab for the Control Centre and Quick Settings menus."""

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QComboBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget,
)

from Application.core import modules, overlay_button
from Application.ui.Settings.ControlCentreShortcutWidget import ControlCentreShortcutWidget
from Application.ui.Settings.card_style import HINT_STYLE, SECTION_STYLE, TITLE_STYLE
from Application.ui.widgets.overlay_layout import (
    DIM_RANGE, OPACITY_RANGE, OVERLAYS, POSITIONS, SIZE_RANGE, OverlayLayout,
)


def add_slider(form, label, value, limits, step, changed, suffix="%"):
    """Add a slider with its value to a form; ``changed`` gets each new value."""
    slider = QSlider(Qt.Orientation.Horizontal)
    slider.setRange(*limits)
    slider.setSingleStep(step)
    slider.setPageStep(step * 2)
    slider.setValue(value)
    slider.setAccessibleName(label)
    number = QLabel(f"{value}{suffix}")
    number.setMinimumWidth(56)

    def update(new_value):
        """Show and report the new value."""
        number.setText(f"{new_value}{suffix}")
        changed(new_value)

    slider.valueChanged.connect(update)
    row = QHBoxLayout()
    row.setSpacing(12)
    row.addWidget(slider, stretch=1)
    row.addWidget(number)
    form.addRow(f"{label}:", row)
    return slider


def add_choice(form, label, options, current, changed):
    """Add a drop-down of (text, value) options to a form; ``changed`` gets the chosen value."""
    box = QComboBox()
    for text, value in options:
        box.addItem(text, value)
    box.setCurrentIndex(max(box.findData(current), 0))
    box.currentIndexChanged.connect(lambda _index: changed(box.currentData()))
    form.addRow(f"{label}:", box)
    return box


def show_choice(box, value):
    """Select an option without reporting it as a change."""
    box.blockSignals(True)
    box.setCurrentIndex(max(box.findData(value), 0))
    box.blockSignals(False)


class SavingPage(QWidget):
    """A scrolling settings page that saves shortly after the last change."""

    def __init__(self, shell, title, description):
        """Build the scroll area with the heading; fill ``self.content``."""
        super().__init__()
        self.shell = shell
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(300)
        self._save_timer.timeout.connect(shell.save_config_file)
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        inner = QWidget()
        scroll.setWidget(inner)
        self.content = QVBoxLayout(inner)
        self.content.setContentsMargins(0, 0, 14, 0)
        self.content.setSpacing(12)
        heading = QLabel(title)
        heading.setStyleSheet(TITLE_STYLE)
        self.content.addWidget(heading)
        self.add_hint(description)

    def add_hint(self, text):
        """Add a grey explanation and return its label."""
        hint = QLabel(text)
        hint.setWordWrap(True)
        hint.setStyleSheet(HINT_STYLE)
        self.content.addWidget(hint)
        return hint

    def add_section(self, title):
        """Add a heading and return the form under it."""
        heading = QLabel(title)
        heading.setStyleSheet(SECTION_STYLE)
        self.content.addSpacing(10)
        self.content.addWidget(heading)
        form = QFormLayout()
        form.setVerticalSpacing(12)
        form.setHorizontalSpacing(20)
        self.content.addLayout(form)
        return form

    def save(self, key, value):
        """Keep a setting and write it to disk shortly after."""
        self.shell.config[key] = value
        self._save_timer.start()

    def hideEvent(self, event):
        """Write a pending change before the page goes away."""
        if self._save_timer.isActive():
            self._save_timer.stop()
            self.shell.save_config_file()
        super().hideEvent(event)


class OverlaySettingsWidget(SavingPage):
    """How the two menus are opened, and how big, where and how see-through they are."""

    def __init__(self, shell):
        """Build the opening options and one group of look options per menu."""
        super().__init__(
            shell, "Overlays",
            "The Control Centre opens over the Home screen and over running apps. Quick Settings "
            "opens from the gear button on the Home screen.",
        )
        self.content.addWidget(ControlCentreShortcutWidget(shell))
        form = QFormLayout()
        form.setHorizontalSpacing(20)
        self.button_choice = add_choice(
            form, "Controller button",
            [("Automatic (Xbox button, or View + Menu when it is in use)", overlay_button.AUTOMATIC),
             ("Xbox button", overlay_button.XBOX),
             ("Hold View + Menu", overlay_button.VIEW_MENU), ("Off", overlay_button.OFF)],
            shell.config.get("_control_centre_button", overlay_button.AUTOMATIC), self._set_button,
        )
        self.content.addLayout(form)
        self.button_status = self.add_hint("")
        listener = getattr(shell, "overlay_button_listener", None)
        if listener is not None:
            listener.conflict_changed.connect(self._show_button_status)
        self._show_button_status()

        for name, title in OVERLAYS.items():
            look = OverlayLayout(shell.config, name)
            form = self.add_section(f"{title} Size and Look")
            add_slider(form, "Size", look.size, SIZE_RANGE, 5, lambda value, n=name: self.save(f"_{n}_size", value))
            add_choice(
                form, "Position", [(position, position) for position in POSITIONS], look.position,
                lambda value, n=name: self.save(f"_{n}_position", value),
            )
            add_slider(
                form, "Card opacity", look.opacity, OPACITY_RANGE, 5,
                lambda value, n=name: self.save(f"_{n}_opacity", value),
            )
            add_slider(
                form, "Darken behind", look.dim, DIM_RANGE, 5, lambda value, n=name: self.save(f"_{n}_dim", value),
            )
            row = QHBoxLayout()
            preview = QPushButton(f"Preview {title}")
            preview.setEnabled(modules.is_active(shell.config, name))
            preview.clicked.connect(shell.show_control_centre if name == "control_centre" else shell.show_quick_settings)
            reset = QPushButton("Reset")
            reset.clicked.connect(lambda _checked=False, n=name: self._reset(n))
            row.addWidget(preview)
            row.addWidget(reset)
            row.addStretch()
            self.content.addLayout(row)
        self.content.addStretch()

    def showEvent(self, event):
        """Show the button chosen on the Controller page since."""
        show_choice(self.button_choice, self.shell.config.get("_control_centre_button", overlay_button.AUTOMATIC))
        self._show_button_status()
        super().showEvent(event)

    def _set_button(self, mode):
        """Apply another controller button."""
        self.save("_control_centre_button", mode)
        self.shell.setup_overlay_button()
        self._show_button_status()

    def _show_button_status(self, _conflict=""):
        """Say which button works at the moment, and why."""
        listener = getattr(self.shell, "overlay_button_listener", None)
        if listener is None:
            self.button_status.setText(
                "The controller button is off: " + modules.status_text(self.shell.config, "control_centre_button")
            )
            return
        how = overlay_button.describe(listener.mode, listener.conflict)
        if not how:
            self.button_status.setText("No controller button opens the Control Centre.")
            return
        reason = f" ({listener.conflict})" if listener.conflict and listener.mode == overlay_button.AUTOMATIC else ""
        self.button_status.setText(f"Right now: {how}{reason}.")

    def _reset(self, name):
        """Go back to the normal look of one menu."""
        for setting in ("size", "position", "opacity", "dim"):
            self.shell.config.pop(f"_{name}_{setting}", None)
        self.shell.save_config_file()
        self.shell.reopen_settings_section("overlays")
