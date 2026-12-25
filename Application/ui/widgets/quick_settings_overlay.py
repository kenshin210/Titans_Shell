"""Quick Settings: keycards that jump straight to common settings pages."""

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from Application.core import modules, screen_recorder
from Application.core.user_manager import current_user_display_name
from Application.ui.widgets.overlay_layout import BackdropMixin, OverlayLayout, cover


# (title, icon, settings section, tab to select inside that section)
QUICK_CARDS = (
    ("Updates", "⟳", "about_device", "System Update"),
    ("Bluetooth", "ᛒ", "bluetooth", None),
    ("Accessibility", "♿", "accessibility", None),
    ("Account & Profiles", "👤", "users", None),
)
RECORD_CARD = "Screen Record"
# Lets the menu disappear before the first frame is recorded.
RECORD_DELAY_MS = 700


class QuickSettingsOverlay(BackdropMixin, QDialog):
    """Overlay opened from the Home gear button.

    The top-right "All Settings" card opens the full Basic or Advanced settings menu (whichever was used last). The
    keycards below open one settings page directly.
    """

    def __init__(self, shell):
        """Build the overlay card, the All Settings card and the keycard grid."""
        super().__init__(shell)
        self.shell = shell
        self.setObjectName("quickSettingsOverlay")
        self.setWindowTitle("Quick Settings")
        self.setModal(True)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        # Let the Home screen and its background video show through.
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.look = OverlayLayout(shell.config, "quick_settings")
        px = self.look.px
        self.apply_theme()

        root = QVBoxLayout(self)
        card = QWidget()
        card.setObjectName("quickSettingsCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(px(28), px(24), px(28), px(24))
        layout.setSpacing(px(20))

        header = QHBoxLayout()
        title_column = QVBoxLayout()
        title = QLabel("Quick Settings")
        title.setObjectName("quickSettingsTitle")
        title_column.addWidget(title)
        hint = QLabel("Choose a card, or open All Settings for everything else.")
        hint.setObjectName("quickSettingsHint")
        title_column.addWidget(hint)
        header.addLayout(title_column)
        header.addStretch()

        self.all_settings_button = QPushButton("⚙  All Settings")
        self.all_settings_button.setObjectName("quickAllSettings")
        self.all_settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.all_settings_button.setMinimumWidth(px(250))
        self.all_settings_button.clicked.connect(lambda: self.open_section(None))
        header.addWidget(self.all_settings_button, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)

        grid = QGridLayout()
        grid.setSpacing(px(16))
        self.card_buttons = []
        cards = QUICK_CARDS
        self.recorder = None
        if modules.is_enabled(shell.config, "screen_recorder"):
            self.recorder = screen_recorder.recorder_for(shell)
            self.recorder.changed.connect(self.refresh)
            cards += ((RECORD_CARD, "⏺", None, None),)
        for index, (label, icon, section, tab) in enumerate(cards):
            button = QPushButton()
            button.setObjectName("quickCard")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMinimumSize(px(165), px(150))
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            button.setProperty("card_label", label)
            button.setAccessibleName(label)
            card_layout = QVBoxLayout(button)
            card_layout.setContentsMargins(px(14), px(16), px(14), px(16))
            card_layout.setSpacing(px(6))
            for text, name in ((icon, "quickCardIcon"), (label, "quickCardTitle"), ("", "quickCardDetail")):
                text_label = QLabel(text)
                text_label.setObjectName(name)
                text_label.setTextFormat(Qt.TextFormat.PlainText)
                text_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                text_label.setWordWrap(True)
                text_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                card_layout.addWidget(text_label)
            button.detail_label = text_label
            if label == RECORD_CARD:
                button.clicked.connect(self.toggle_recording)
            else:
                button.clicked.connect(
                    lambda _checked=False, s=section, t=tab: self.open_section(s, t)
                )
            grid.addWidget(button, 0, index)
            self.card_buttons.append(button)
        layout.addLayout(grid)

        footer = QHBoxLayout()
        footer.addStretch()
        self.close_button = QPushButton("Close  (Esc)")
        self.close_button.setObjectName("quickClose")
        self.close_button.clicked.connect(self.reject)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)

        self.look.place(root, card, 980)

        self.refresh()
        service = getattr(shell, "_shell_update_service", None)
        if service is not None:
            service.changed.connect(self.refresh)

    def apply_theme(self):
        """Style the overlay from the shell accent colour and high-contrast setting."""
        config = getattr(self.shell, "config", {})
        accent = getattr(self.shell, "get_theme_color", lambda: "#DC143C")()
        high_contrast = config.get("_high_contrast", False)
        surface = self.look.surface(high_contrast)
        card_surface = "#101010" if high_contrast else "rgba(40, 40, 40, 200)"
        muted = "#FFFFFF" if high_contrast else "#BBBBBB"
        focus = "#FFFF00" if high_contrast else accent
        border = "#FFFFFF" if high_contrast else "rgba(255, 255, 255, 30)"
        self.setStyleSheet(self.look.scale_css(
            f"""
            QWidget#quickSettingsCard {{
                background-color: {surface}; border: 2px solid {accent}; border-radius: 14px;
            }}
            QLabel {{ color: #FFFFFF; background: transparent; }}
            QLabel#quickSettingsTitle {{ font-size: 26px; font-weight: bold; }}
            QLabel#quickSettingsHint {{ color: {muted}; font-size: 15px; }}
            QPushButton {{
                background-color: {card_surface}; color: #FFFFFF;
                border: 2px solid {border}; border-radius: 12px;
                padding: 12px 18px; font-size: 16px;
            }}
            QPushButton#quickCard {{ padding: 0px; }}
            QLabel#quickCardIcon {{ font-size: 34px; }}
            QLabel#quickCardTitle {{ font-size: 19px; font-weight: bold; }}
            QLabel#quickCardDetail {{ color: {muted}; font-size: 14px; }}
            QPushButton#quickAllSettings {{
                font-size: 16px; font-weight: bold; padding: 12px 20px;
            }}
            QPushButton:hover, QPushButton:focus {{
                border: 3px solid {focus}; background-color: rgba(65, 65, 65, 220);
            }}
            """
        ))

    def refresh(self):
        """Update each card's detail line."""
        for button in self.card_buttons:
            button.detail_label.setText(self._detail(button.property("card_label")))

    def _detail(self, label):
        """Return the one-line status shown under a keycard's title."""
        if label == "Updates":
            service = getattr(self.shell, "_shell_update_service", None)
            if service is None:
                return "System and shell updates"
            if getattr(service, "available", False):
                return "Shell update available"
            return f"Version {service.current_version or 'unknown'}"
        if label == "Bluetooth":
            return "Devices and controllers"
        if label == "Accessibility":
            return "Text, contrast and motion"
        if label == RECORD_CARD:
            return self._record_detail()
        return current_user_display_name()

    def _record_detail(self):
        """Return the recording state shown on the Screen Record card."""
        if self.recorder.stopping and self.recorder.recording:
            return "Saving..."
        if self.recorder.recording:
            return f"Recording {self.recorder.elapsed_text()}\nPress to stop"
        if modules.missing_requirements("screen_recorder"):
            return "Needs a package. Press to install it"
        return self.recorder.message or "Press to start"

    def toggle_recording(self):
        """Start or stop a recording, or open System Update when the recorder is missing."""
        if self.recorder.recording:
            self.recorder.stop()
        elif modules.missing_requirements("screen_recorder"):
            self.open_section("about_device", "System Update")
        else:
            shell, recorder = self.shell, self.recorder
            self.accept()
            QTimer.singleShot(
                RECORD_DELAY_MS,
                lambda: recorder.start(shell.screen().name() if shell.screen() else ""),
            )

    def open_section(self, section, tab=None):
        """Close the overlay, then open full settings (at a section, if given)."""
        self.accept()
        QTimer.singleShot(0, lambda: self.shell.open_settings_section(section, tab))

    def showEvent(self, event):
        """Cover the shell window and focus the All Settings card."""
        super().showEvent(event)
        cover(self, self.shell)
        self.raise_()
        self.all_settings_button.setFocus()

    def handle_controller_action(self, action):
        """B closes, A activates the focused card, the D-pad moves between cards."""
        if action == "back":
            self.reject()
        elif action == "select":
            focused = self.focusWidget()
            if isinstance(focused, QPushButton):
                focused.click()
        elif action in ("right", "down"):
            self.focusNextChild()
        elif action in ("left", "up"):
            self.focusPreviousChild()
        return True
