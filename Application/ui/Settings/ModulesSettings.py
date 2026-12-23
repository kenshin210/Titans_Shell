"""Settings page that turns optional Titans Shell modules on and off."""

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QCheckBox, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from Application.core import modules
from Application.ui.Settings.DebugLogging import log_info


def apply_module_change(shell, key):
    """Apply a module switch to the running shell where it can be done live."""
    handler = getattr(shell, "apply_module", None)
    if callable(handler):
        handler(key)


class ModulesSettingsWidget(QWidget):
    def __init__(self, shell):
        """List every optional module with its switch and current status."""
        super().__init__()
        self.shell = shell
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        outer.addWidget(scroll)
        content = QWidget()
        content.setStyleSheet("background: transparent;")
        scroll.setWidget(content)

        layout = QVBoxLayout(content)
        layout.setContentsMargins(35, 35, 35, 35)
        layout.setSpacing(10)
        title = QLabel("Modules")
        title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold;")
        layout.addWidget(title)
        intro = QLabel(
            "Turn optional features on or off. A module whose packages or programs are not "
            "installed is skipped automatically and Titans keeps working without it."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #BBBBBB; font-size: 15px;")
        layout.addWidget(intro)

        self.status_labels = {}
        focus_key = getattr(shell, "_modules_focus_key", None)
        shell._modules_focus_key = None
        for module in modules.MODULES:
            checkbox = QCheckBox(module.label)
            checkbox.setStyleSheet("color: #FFFFFF; font-size: 17px; font-weight: bold; margin-top: 12px;")
            checkbox.setChecked(modules.is_enabled(shell.config, module.key))
            checkbox.toggled.connect(lambda checked, key=module.key: self.toggle(key, checked))
            layout.addWidget(checkbox)
            if module.key == focus_key:
                QTimer.singleShot(0, lambda box=checkbox, area=scroll: (
                    box.setFocus(), area.ensureWidgetVisible(box)
                ))
            description = QLabel(module.description)
            description.setWordWrap(True)
            description.setStyleSheet("color: #999999; font-size: 14px; margin-left: 26px;")
            layout.addWidget(description)
            status = QLabel()
            status.setWordWrap(True)
            status.setTextFormat(Qt.TextFormat.PlainText)
            status.setStyleSheet("color: #DDDDDD; font-size: 14px; margin-left: 26px;")
            layout.addWidget(status)
            self.status_labels[module.key] = status
            self.update_status(module.key, changed=module.key in getattr(shell, "_restart_note_modules", ()))
        layout.addStretch()

    def update_status(self, key, changed=False):
        """Refresh the status line under one module."""
        text = modules.status_text(self.shell.config, key)
        if changed and modules.get(key).applies == "restart" and not modules.missing_requirements(key):
            text += " Restart Titans to apply this change."
        self.status_labels[key].setText(text)

    def toggle(self, key, checked):
        """Save a module switch and apply it."""
        modules.set_enabled(self.shell.config, key, checked)
        self.shell.save_config_file()
        log_info(f"Module {key} {'enabled' if checked else 'disabled'}.")
        apply_module_change(self.shell, key)
        self.update_status(key, changed=True)
        if modules.get(key).applies == "restart":
            self.shell._restart_note_modules = getattr(self.shell, "_restart_note_modules", set()) | {key}
        # Rebuild the open settings so pages of this module match its new state.
        reopen = getattr(self.shell, "reopen_settings_section", None)
        if callable(reopen):
            self.shell._modules_focus_key = key
            QTimer.singleShot(0, lambda: reopen("modules"))


def module_page(shell, key, build_page):
    """Build a settings page for a module, or a notice when it is off or unavailable."""
    if modules.is_active(shell.config, key):
        return build_page()
    module = modules.get(key)
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.setContentsMargins(35, 35, 35, 35)
    layout.setSpacing(14)
    title = QLabel(module.label)
    title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold;")
    layout.addWidget(title)
    message = QLabel(modules.status_text(shell.config, key))
    message.setWordWrap(True)
    message.setTextFormat(Qt.TextFormat.PlainText)
    message.setStyleSheet("color: #DDDDDD; font-size: 15px;")
    layout.addWidget(message)
    if not modules.missing_requirements(key):
        button = QPushButton(f"Turn on {module.label}")

        def enable():
            modules.set_enabled(shell.config, key, True)
            shell.save_config_file()
            apply_module_change(shell, key)
            if module.applies == "restart":
                message.setText("Turned on. Restart Titans to apply this change.")
                button.setEnabled(False)
                return
            reopen = getattr(shell, "reopen_settings_section", None)
            if callable(reopen):
                reopen(key)

        button.clicked.connect(enable)
        layout.addWidget(button)
    hint = QLabel("All optional features are listed under Advanced Menu > General > Modules.")
    hint.setStyleSheet("color: #888888; font-size: 13px;")
    layout.addWidget(hint)
    layout.addStretch()
    return page
