"""Settings page that turns optional Titans Shell modules on and off."""

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QCheckBox, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from Application.core import modules, packages, titans_cast
from Application.ui.Settings.AsyncTask import TaskRunnerMixin, command_error, run_command
from Application.ui.Settings.DebugLogging import log_info, log_warning


def apply_module_change(shell, key):
    """Apply a module switch to the running shell where it can be done live."""
    handler = getattr(shell, "apply_module", None)
    if callable(handler):
        handler(key)


_BUTTON_STYLE = (
    "QPushButton { background-color: rgba(45, 45, 45, 200); color: #FFFFFF; font-size: 15px;"
    " padding: 8px 18px; margin-left: 26px; border-radius: 8px; border: 1px solid rgba(255, 255, 255, 40); }"
    "QPushButton:focus, QPushButton:hover { background-color: rgba(75, 75, 75, 220); }"
    "QPushButton:disabled { color: #777777; }"
)


class ModulesSettingsWidget(QWidget):
    def __init__(self, shell):
        """List every optional module with its switch and current status."""
        super().__init__()
        self.shell = shell
        # Looks like the tabbed settings pages, whose card lies on a second dark layer.
        self.setObjectName("settingsCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            "QWidget#settingsCard { background-color: rgba(22, 22, 22, 247);"
            " border: 1px solid rgba(255, 255, 255, 30); border-radius: 14px; }"
        )
        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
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
        self._focus_target = None
        self._scroll = scroll
        for module in modules.MODULES:
            checkbox = QCheckBox(module.label)
            checkbox.setStyleSheet("color: #FFFFFF; font-size: 17px; font-weight: bold; margin-top: 12px;")
            checkbox.setChecked(modules.is_enabled(shell.config, module.key))
            checkbox.toggled.connect(lambda checked, key=module.key: self.toggle(key, checked))
            layout.addWidget(checkbox)
            if module.key == focus_key:
                self._focus_target = checkbox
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
            if module.key == "titans_cast":
                layout.addWidget(self._cast_download_button())
            self.update_status(module.key, changed=module.key in getattr(shell, "_restart_note_modules", ()))
        layout.addStretch()

    def _cast_download_button(self):
        """Shortcut to the Titans Cast page, where the receiver can be downloaded."""
        found = titans_cast.find_binary(self.shell.config.get("_titans_cast_receiver_path", ""))
        button = QPushButton("Manage Titans Cast" if found else "Download Titans Cast")
        button.setStyleSheet(_BUTTON_STYLE)
        button.setEnabled(modules.is_active(self.shell.config, "titans_cast"))
        button.clicked.connect(lambda: QTimer.singleShot(0, lambda: self.shell.reopen_settings_section("titans_cast")))
        return button

    def restore_focus(self):
        """Put focus back on the switch that was just changed (after a rebuild)."""
        box = self._focus_target
        self._focus_target = None
        if box is not None and box.isVisible():
            box.setFocus()
            self._scroll.ensureWidgetVisible(box)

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


class PackageInstallButton(QPushButton, TaskRunnerMixin):
    """Installs the pacman package a module is missing, then reopens its page."""

    def __init__(self, shell, module, message, section=None):
        super().__init__(f"Install {module.system_package}")
        self.shell, self.module, self.message = shell, module, message
        self.section = section or module.key
        self.clicked.connect(self.install)

    def install(self):
        """Install the package in the background."""
        package = self.module.system_package
        command = packages.install_command(package)
        if command is None:
            self.message.setText(f"Administrator access is not available. Install the package {package} yourself.")
            return
        self.setEnabled(False)
        self.message.setText(f"Installing {package}...")
        self.run_async(lambda: run_command(command, timeout=900), self._finished)

    def _finished(self, result):
        self.setEnabled(True)
        failed = isinstance(result, Exception) or result.returncode != 0
        if failed or modules.missing_requirements(self.module.key):
            reason = str(result) if isinstance(result, Exception) else command_error(result)
            log_warning(f"Could not install {self.module.system_package}.", details=reason)
            self.message.setText(f"Could not install {self.module.system_package}: {reason[-400:]}")
            return
        log_info(f"Installed {self.module.system_package}.")
        apply_module_change(self.shell, self.module.key)
        self.shell.reopen_settings_section(self.section)


def module_page(shell, key, build_page, section=None):
    """Build a settings page for a module, or a notice when it is off or unavailable.

    ``section`` is the name of the page in the menu when it is not the module's own.
    """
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
                reopen(section or key)

        button.clicked.connect(enable)
        layout.addWidget(button)
    elif module.system_package:
        layout.addWidget(PackageInstallButton(shell, module, message, section))
    hint = QLabel("All optional features are listed under Advanced Menu > Modules.")
    hint.setStyleSheet("color: #888888; font-size: 13px;")
    layout.addWidget(hint)
    layout.addStretch()
    return page
