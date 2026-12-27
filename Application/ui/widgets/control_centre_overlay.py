"""Focusable quick-settings overlay for the shell."""

import platform
import time

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from Application.core import modules, performance, screen_recorder
from Application.core.control_centre import ControlCentreManager
from Application.ui.Settings.AsyncTask import TaskRunnerMixin
from Application.ui.controller_navigation import handle_focused_widget_input
from Application.ui.widgets.overlay_layout import BackdropMixin, OverlayLayout, cover

# Lets the menu disappear before the first frame is recorded.
RECORD_DELAY_MS = 700


class ControlCentreOverlay(BackdropMixin, QDialog, TaskRunnerMixin):
    """Quick controls and system status presented over the shell."""

    def __init__(self, shell):
        """Build the full-screen Control Centre overlay on top of the shell:
        Wi-Fi/Bluetooth toggle buttons, debounced volume and brightness
        sliders, and status labels, with a 10-second timer that refreshes the
        system status while the overlay is open."""
        super().__init__(shell)
        self.shell = shell
        self.manager = ControlCentreManager()
        self.opened_at = time.monotonic()
        self._refresh_running = False
        self._pending_sliders = set()
        self._slider_timers = {}
        self._slider_values = {}
        self.setObjectName("controlCentreOverlay")
        self.setWindowTitle("Control Centre")
        self.setModal(True)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        # Let the shell and its background video show through.
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.look = OverlayLayout(shell.config, "control_centre")
        px = self.look.px
        self.apply_theme()

        root = QVBoxLayout(self)
        card = QWidget()
        card.setObjectName("controlCentreCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(px(28), px(24), px(28), px(24))
        card_layout.setSpacing(px(18))

        header = QHBoxLayout()
        title = QLabel("Control Centre")
        title.setObjectName("controlCentreTitle")
        header.addWidget(title)
        header.addStretch()
        self.close_button = QPushButton("Close  (Esc)")
        self.close_button.clicked.connect(self.reject)
        header.addWidget(self.close_button)
        card_layout.addLayout(header)

        self.system_status = QLabel()
        self.system_status.setObjectName("controlCentreStatus")
        self.system_status.setWordWrap(True)
        card_layout.addWidget(self.system_status)

        toggles = QHBoxLayout()
        self.wifi_button = QPushButton("Wi-Fi")
        self.wifi_button.setCheckable(True)
        self.wifi_button.toggled.connect(self._set_wifi)
        toggles.addWidget(self.wifi_button)
        self.bluetooth_button = QPushButton("Bluetooth")
        self.bluetooth_button.setCheckable(True)
        self.bluetooth_button.toggled.connect(self._set_bluetooth)
        toggles.addWidget(self.bluetooth_button)
        card_layout.addLayout(toggles)
        self._add_tools(card_layout)

        controls = QFormLayout()
        self.volume_slider = self._slider()
        self.volume_value = QLabel("Unavailable")
        controls.addRow("Volume:", self._slider_row(self.volume_slider, self.volume_value))
        self.brightness_slider = self._slider()
        self.brightness_value = QLabel("Unavailable")
        controls.addRow(
            "Brightness:",
            self._slider_row(self.brightness_slider, self.brightness_value),
        )
        card_layout.addLayout(controls)

        self.status_label = QLabel("Checking available controls…")
        self.status_label.setObjectName("controlCentreStatus")
        self.status_label.setWordWrap(True)
        card_layout.addWidget(self.status_label)
        self.volume_slider.valueChanged.connect(
            lambda value: self._schedule_slider("volume", value)
        )
        self.brightness_slider.valueChanged.connect(
            lambda value: self._schedule_slider("brightness", value)
        )

        self.look.place(root, card, 760)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh_status)
        self.refresh_timer.start(10_000)
        self.finished.connect(lambda _result: self.refresh_timer.stop())
        self.refresh_status()

    def apply_theme(self):
        """Restyle the overlay from the shell's theme: use the accent color for
        borders and checked states, and switch to a black, yellow-focus palette
        when high-contrast mode is enabled."""
        config = getattr(self.shell, "config", {})
        accent = getattr(self.shell, "get_theme_color", lambda: "#DC143C")()
        high_contrast = config.get("_high_contrast", False)
        surface = self.look.surface(high_contrast)
        control_surface = "#101010" if high_contrast else "rgba(35, 35, 35, 180)"
        text_color = "#FFFFFF"
        muted_color = "#FFFFFF" if high_contrast else "#DDDDDD"
        focus_color = "#FFFF00" if high_contrast else accent
        border_color = "#FFFFFF" if high_contrast else "rgba(255, 255, 255, 30)"
        self.setStyleSheet(self.look.scale_css(
            f"""
            QWidget#controlCentreCard {{
                background-color: {surface}; color: {text_color};
                border: 2px solid {accent}; border-radius: 14px;
            }}
            QLabel {{ color: {text_color}; font-size: 14px; }}
            QLabel#controlCentreTitle {{ font-size: 26px; font-weight: bold; }}
            QLabel#controlCentreStatus {{ color: {muted_color}; font-size: 15px; }}
            QPushButton, QCheckBox {{
                background-color: {control_surface}; color: {text_color};
                padding: 10px 16px; border: 2px solid {border_color};
                border-radius: 8px; font-size: 16px;
            }}
            QPushButton:hover, QPushButton:focus, QCheckBox:focus, QSlider:focus {{
                border: 3px solid {focus_color};
            }}
            QPushButton:checked {{
                background-color: {accent}; border-color: {accent}; color: #FFFFFF;
            }}
            QPushButton:disabled, QCheckBox:disabled, QSlider:disabled {{
                color: {muted_color};
            }}
            QCheckBox::indicator {{
                width: 20px; height: 20px; border: 2px solid {border_color};
                border-radius: 4px; background: {control_surface};
            }}
            QCheckBox::indicator:checked {{
                background-color: {accent}; border-color: {accent};
            }}
            QSlider::groove:horizontal {{
                height: 8px; background: {control_surface}; border-radius: 4px;
            }}
            QSlider::handle:horizontal {{
                width: 20px; margin: -7px 0; border-radius: 10px;
                background-color: {accent};
            }}
            """
        ))

    @staticmethod
    def _slider():
        """Create a horizontal 0-100 slider sized for the quick-settings card."""
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, 100)
        return slider

    @staticmethod
    def _slider_row(slider, label):
        """Wrap a slider and its value label in a single row widget for a form layout."""
        row = QHBoxLayout()
        row.addWidget(slider, stretch=1)
        row.addWidget(label)
        container = QWidget()
        container.setLayout(row)
        return container

    def showEvent(self, event):
        """Cover the shell, or the running app, and give focus to the close button."""
        super().showEvent(event)
        cover(self, self.shell)
        self.raise_()
        self.close_button.setFocus()

    def _add_tools(self, layout):
        """Add the Screen Record and Performance buttons whose modules are on."""
        config = self.shell.config
        self.recorder = self.record_button = self.performance_button = None
        row = QHBoxLayout()
        if modules.is_enabled(config, "screen_recorder"):
            self.recorder = screen_recorder.recorder_for(self.shell)
            self.record_button = QPushButton()
            self.record_button.clicked.connect(self.toggle_recording)
            self.recorder.changed.connect(self.refresh_tools)
            row.addWidget(self.record_button)
        if modules.is_enabled(config, "performance"):
            self.performance_button = QPushButton()
            self.performance_button.setCheckable(True)
            self.performance_button.clicked.connect(self.toggle_performance)
            row.addWidget(self.performance_button)
        if row.count():
            layout.addLayout(row)
        self.refresh_tools()

    def refresh_tools(self):
        """Show whether a recording and the performance display are on."""
        if self.record_button is not None:
            if self.recorder.recording:
                state = "Saving..." if self.recorder.stopping else f"Stop ({self.recorder.elapsed_text()})"
            elif modules.missing_requirements("screen_recorder"):
                state = "Not installed"
            else:
                state = "Start"
            self.record_button.setText(f"⏺ Screen Record · {state}")
        if self.performance_button is not None:
            visible = performance.display_for(self.shell).visible
            self.performance_button.setChecked(visible)
            self.performance_button.setText(f"📊 Performance · {'On' if visible else 'Off'}")

    def toggle_recording(self):
        """Start or stop a recording; the menu closes first so it is not filmed."""
        if self.recorder.recording:
            self.recorder.stop()
        elif modules.missing_requirements("screen_recorder"):
            self.status_label.setText(modules.status_text(self.shell.config, "screen_recorder"))
        else:
            shell, recorder = self.shell, self.recorder
            self.accept()
            QTimer.singleShot(
                RECORD_DELAY_MS,
                lambda: recorder.start(shell.screen().name() if shell.screen() else ""),
            )

    def toggle_performance(self):
        """Show or hide the performance display."""
        display = performance.display_for(self.shell)
        display.set_visible(not display.visible)
        self.refresh_tools()
        hint = display.fps_hint()
        if display.visible and hint:
            self.status_label.setText(hint)

    def refresh_status(self):
        """Asynchronously fetch the current system status, skipping if a fetch is already in flight."""
        if self._refresh_running:
            return
        self._refresh_running = True
        self.run_async(self.manager.get_status, self._apply_status)

    def _apply_status(self, result):
        """Apply a fetched status snapshot to the UI: sync the toggles and
        sliders, update the host/network/battery summary line, and list any
        controls that are unavailable on this system."""
        self._refresh_running = False
        if isinstance(result, Exception):
            self.status_label.setText(f"Could not read system status: {result}")
            return

        wifi = result["wifi"]
        bluetooth = result["bluetooth"]
        self._set_toggle(self.wifi_button, wifi)
        self._set_toggle(self.bluetooth_button, bluetooth)
        self._set_slider(self.volume_slider, self.volume_value, result["volume"], "volume")
        self._set_slider(
            self.brightness_slider,
            self.brightness_value,
            result["brightness"],
            "brightness",
        )

        battery = "--"
        indicator = getattr(self.shell, "battery_indicator", None)
        if indicator is not None and hasattr(indicator, "percent_label"):
            battery = indicator.percent_label.text()
        self.system_status.setText(
            f"{platform.node()}  •  {result['network_status']}  •  Battery: {battery}"
        )
        unavailable = [
            f"{name}: {result[name]['detail']}"
            for name in ("wifi", "bluetooth", "volume", "brightness")
            if not result[name]["available"]
        ]
        self.status_label.setText(
            "Unavailable controls — " + "; ".join(unavailable)
            if unavailable
            else "All quick-setting controls are available."
        )

    @staticmethod
    def _set_toggle(button, state):
        """Sync a toggle button with a status dict without re-triggering its
        signal, appending the detail text to the button label."""
        button.blockSignals(True)
        button.setChecked(state["enabled"])
        button.setEnabled(state["available"])
        detail = state["detail"]
        button.setText(f"{button.text().split(' · ')[0]} · {detail}")
        button.blockSignals(False)

    def _set_slider(self, slider, label, state, name):
        """Sync a slider and its value label with a status dict without
        re-triggering signals, noting in the status line when the control is unavailable."""
        available = state["available"]
        slider.blockSignals(True)
        slider.setValue(state["value"])
        slider.setEnabled(available)
        slider.blockSignals(False)
        label.setText(f"{state['value']}%" if available else "Unavailable")
        if not available:
            self.status_label.setText(f"{name.title()} unavailable: {state['detail']}")

    def _run_setting(self, operation):
        """Run a settings-changing operation asynchronously, showing progress in the status line."""
        self.status_label.setText("Applying setting…")
        self.run_async(operation, self._setting_finished)

    def _setting_finished(self, result):
        """Report the outcome of an applied setting in the status line and
        schedule a status refresh to reflect the actual system state."""
        if isinstance(result, Exception):
            self.status_label.setText(f"Setting failed: {result}")
        elif result[0]:
            self.status_label.setText("Setting applied.")
            QTimer.singleShot(300, self.refresh_status)
        else:
            self.status_label.setText(f"Setting failed: {result[1]}")
            QTimer.singleShot(300, self.refresh_status)

    def _set_wifi(self, enabled):
        """Apply the Wi-Fi toggle asynchronously via the control-centre manager."""
        self._run_setting(lambda: self.manager.set_wifi_enabled(enabled))

    def _set_bluetooth(self, enabled):
        """Apply the Bluetooth toggle asynchronously via the control-centre manager."""
        self._run_setting(lambda: self.manager.set_bluetooth_enabled(enabled))

    def _schedule_slider(self, name, value):
        """Debounce slider changes: remember the latest value and restart a
        180ms single-shot timer so the setting is applied only after the user
        stops dragging."""
        self._slider_values[name] = value
        if name not in self._slider_timers:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda n=name: self._apply_slider(n))
            self._slider_timers[name] = timer
        self._pending_sliders.add(name)
        self._slider_timers[name].start(180)

    def _apply_slider(self, name):
        """Apply the debounced value of the named slider to the matching
        volume or brightness setter."""
        self._pending_sliders.discard(name)
        operation = (
            self.manager.set_volume if name == "volume"
            else self.manager.set_brightness
        )
        value = self._slider_values[name]
        self._run_setting(lambda: operation(value))

    def handle_controller_action(self, action):
        """Dispatch a controller action forwarded by the shell: B closes, A
        clicks the focused button/checkbox, left/right adjust the focused
        widget, and up/down move focus. Always returns True (consumed)."""
        if action == "back":
            self.reject()
            return True
        if action == "select":
            focused = self.focusWidget()
            if isinstance(focused, (QPushButton, QCheckBox)):
                focused.click()
                return True
        if action in ("left", "right") and handle_focused_widget_input(action):
            return True
        if action == "up":
            self.focusPreviousChild()
            return True
        if action == "down":
            self.focusNextChild()
            return True
        return True


