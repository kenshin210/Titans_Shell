"""Settings page for the Titans Cast Receiver."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from Application.core import cast_autosetup, cast_installer, titans_cast
from Application.styles import load_stylesheet
from Application.ui.dialogs.themed_message_box import ThemedMessageBox
from Application.ui.Settings.AsyncTask import TaskRunnerMixin
from Application.ui.Settings.DebugLogging import log_warning


class TitansCastSettingsWidget(QWidget, TaskRunnerMixin):
    def __init__(self, shell):
        """Build the page: receiver name, start/stop, status and startup options."""
        super().__init__()
        self.shell = shell
        self.receiver = titans_cast.receiver_for(shell)
        self.installer = titans_cast.installer_for(shell)

        self.setObjectName("soundDisplaySettings")
        self.setStyleSheet(load_stylesheet(theme_color=shell.get_theme_color()))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(35, 35, 35, 35)
        layout.setSpacing(14)

        title = QLabel("Titans Cast")
        title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold;")
        layout.addWidget(title)

        description = QLabel(
            "Turn this device into a Cast receiver with Titans Cast Receiver. "
            "Cast from Chrome (started with the Titans certificate), VLC, the Titans Cast "
            "Android app or the YouTube app, and pick the receiver name shown below."
        )
        description.setWordWrap(True)
        description.setStyleSheet("color: #BBBBBB; font-size: 15px;")
        layout.addWidget(description)

        self.name_banner = QLabel()
        self.name_banner.setTextFormat(Qt.TextFormat.PlainText)
        self.name_banner.setStyleSheet("color: #FFFFFF; font-size: 20px; font-weight: bold;")
        layout.addWidget(self.name_banner)

        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #DDDDDD;")
        layout.addWidget(self.status)

        buttons = QHBoxLayout()
        self.start_button = QPushButton("Start receiver")
        self.start_button.clicked.connect(self.receiver.start)
        buttons.addWidget(self.start_button)
        self.stop_button = QPushButton("Stop receiver")
        self.stop_button.clicked.connect(self.receiver.stop)
        buttons.addWidget(self.stop_button)
        layout.addLayout(buttons)

        self.download_status = QLabel()
        self.download_status.setTextFormat(Qt.TextFormat.PlainText)
        self.download_status.setWordWrap(True)
        self.download_status.setStyleSheet("color: #DDDDDD;")
        layout.addWidget(self.download_status)
        download_row = QHBoxLayout()
        self.download_button = QPushButton()
        self.download_button.clicked.connect(lambda: self.check_download())
        download_row.addWidget(self.download_button)
        self.cancel_button = QPushButton("Cancel download")
        self.cancel_button.clicked.connect(self.cancel_download)
        download_row.addWidget(self.cancel_button)
        layout.addLayout(download_row)

        name_label = QLabel("Receiver name (shown in the Cast list on your devices)")
        name_label.setStyleSheet("color: #FFFFFF;")
        layout.addWidget(name_label)
        name_row = QHBoxLayout()
        self.name_edit = QLineEdit(titans_cast.configured_name())
        self.name_edit.setMaxLength(64)
        name_row.addWidget(self.name_edit)
        save_name = QPushButton("Save name")
        save_name.clicked.connect(self.save_name)
        name_row.addWidget(save_name)
        layout.addLayout(name_row)

        self.autostart = QCheckBox("Start the receiver when Titans starts")
        self.autostart.setStyleSheet("color: #FFFFFF;")
        self.autostart.setChecked(bool(shell.config.get("_titans_cast_autostart", True)))
        self.autostart.toggled.connect(self._autostart_toggled)
        layout.addWidget(self.autostart)

        self.auto_setup = QCheckBox("Download, build and repair the receiver automatically (about 7.5 GB)")
        self.auto_setup.setStyleSheet("color: #FFFFFF;")
        self.auto_setup.setChecked(bool(shell.config.get(cast_autosetup.SETTING, True)))
        self.auto_setup.toggled.connect(self._auto_setup_toggled)
        layout.addWidget(self.auto_setup)

        self.show_home = QCheckBox("Show the receiver name on the Home screen")
        self.show_home.setStyleSheet("color: #FFFFFF;")
        self.show_home.setChecked(bool(shell.config.get("_titans_cast_show_home", True)))
        self.show_home.toggled.connect(self._show_home_toggled)
        layout.addWidget(self.show_home)

        path_label = QLabel("Receiver program (leave empty to find it automatically)")
        path_label.setStyleSheet("color: #FFFFFF;")
        layout.addWidget(path_label)
        self.path_edit = QLineEdit(shell.config.get("_titans_cast_receiver_path", ""))
        self.path_edit.setPlaceholderText("for example: ~/Desktop/Titans-Cast-Reciever/build/titans-cast-receiver")
        self.path_edit.editingFinished.connect(self._path_changed)
        layout.addWidget(self.path_edit)

        layout.addStretch()
        for button in self.findChildren(QPushButton):
            button.setObjectName("soundDisplayButton")
        for control in self.findChildren(QLineEdit):
            control.setStyleSheet(
                "QLineEdit { background-color: rgba(35, 35, 35, 200); color: #FFFFFF; padding: 8px 12px;"
                " border: 2px solid rgba(255, 255, 255, 30); border-radius: 8px; }"
            )
        self.receiver.changed.connect(self._receiver_changed)
        self.installer.changed.connect(self._installer_changed)
        self.installer.finished.connect(self._installed)
        self._installer_changed()
        self._receiver_changed()
        self.receiver.refresh()
        self.check_health()

    # ----- download -------------------------------------------------------
    def check_download(self):
        """Check this PC can build the receiver, then ask before downloading."""
        self.download_button.setEnabled(False)
        self.download_status.setText("Checking this PC...")
        self.run_async(cast_installer.preflight, self._confirm_download)

    def _confirm_download(self, missing):
        self._installer_changed()
        if self.installer.running:
            return
        if isinstance(missing, Exception):
            self.download_status.setText(str(missing))
            return
        if cast_installer.is_installed():
            message = "Get the newest Titans Cast? It is rebuilt when there is something new or it no longer works."
            if self.receiver.owns_process():
                message += " Restart the receiver afterwards to use it."
        else:
            message = (
                f"Download Titans Cast from github.com/{cast_installer.REPOSITORY} and build it on this PC? "
                "This takes about 7.5 GB of disk space and can take 5 to 30 minutes, depending on the PC and connection. "
                "You can keep using Titans meanwhile."
            )
            if self.installer.needs_approval:
                message = "Continue installing Titans Cast?"
        if missing:
            message += " These system packages will be installed first: " + ", ".join(missing) + "."
        dialog = ThemedMessageBox(
            self.shell, title="Download Titans Cast", message=message, theme_color=self.shell.get_theme_color())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.installer.start(missing)

    def cancel_download(self):
        """Stop the download, and do not start it again by itself."""
        if self.installer.background:
            self.auto_setup.setChecked(False)
        self.installer.cancel()

    def _installer_changed(self):
        """Show the download progress, or where the receiver program is."""
        installer = self.installer
        self.download_button.setEnabled(not installer.running)
        self.download_button.setText("Update Titans Cast" if cast_installer.is_installed() else "Download Titans Cast")
        self.cancel_button.setVisible(installer.running)
        self.cancel_button.setEnabled(installer.can_cancel)
        if installer.running:
            self.download_status.setText(f"{installer.step}\n{installer.last_line[-160:]}".strip())
            return
        found = titans_cast.find_binary(self.shell.config.get("_titans_cast_receiver_path", ""))
        location = f"Receiver program: {found}" if found else "The receiver program is not on this PC yet."
        self.download_status.setText(f"{installer.message}\n{location}".strip())

    def _installed(self, success):
        """Show the path in use, which changes when another copy existed before."""
        if success:
            self.path_edit.setText(self.shell.config.get("_titans_cast_receiver_path", ""))
        self._receiver_changed()
        if self.installer.needs_approval and self.isVisible():
            self.check_download()  # Asks for the extra packages straight away.
        else:
            self.check_health()

    def check_health(self):
        """Look in the background whether the downloaded copy still has everything it needs."""
        self.run_async(cast_installer.health_problem, self._show_health)

    def _show_health(self, problem):
        """Show a problem found by the check."""
        if isinstance(problem, Exception):
            log_warning(f"Titans Cast could not be checked: {problem}")
        elif problem and not self.installer.running:
            self.download_status.setText(f"{self.download_status.text()}\n{problem}".strip())

    def save_name(self):
        """Validate and store the receiver name; restart Titans' receiver to apply it."""
        name = self.name_edit.text().strip()
        problem = titans_cast.validate_name(name)
        if problem:
            self.receiver.message = problem
            self._receiver_changed()
            return
        try:
            titans_cast.write_name(name)
        except OSError as error:
            self.receiver.message = f"Could not save the name: {error}"
            self._receiver_changed()
            return
        if self.receiver.owns_process():
            self.receiver.message = f"Saved. Restarting the receiver as \"{name}\"..."
            self.receiver.process.finished.connect(self._start_after_restart)
            self.receiver.stop()
        elif self.receiver.is_running():
            self.receiver.message = f"Saved. Restart the receiver to use \"{name}\"."
        else:
            self.receiver.message = f"Saved. Senders will see \"{name}\"."
        self.receiver.changed.emit()

    def _start_after_restart(self, *_):
        self.receiver.process.finished.disconnect(self._start_after_restart)
        self.receiver.start()

    def _autostart_toggled(self, checked):
        self.shell.config["_titans_cast_autostart"] = bool(checked)
        self.shell.save_config_file()

    def _auto_setup_toggled(self, checked):
        if checked:
            self.shell.config[cast_autosetup.SETTING] = True
            self.shell.save_config_file()
            cast_autosetup.setup_for(self.shell).begin(0)
        else:
            cast_autosetup.setup_for(self.shell).turn_off()

    def _show_home_toggled(self, checked):
        self.shell.config["_titans_cast_show_home"] = bool(checked)
        self.shell.save_config_file()
        if hasattr(self.shell, "update_cast_label"):
            self.shell.update_cast_label()

    def _path_changed(self):
        self.shell.config["_titans_cast_receiver_path"] = self.path_edit.text().strip()
        self.shell.save_config_file()

    def _receiver_changed(self):
        """Sync labels and buttons with the receiver state."""
        receiver = self.receiver
        self.name_banner.setText(f"Cast to: {receiver.name()}")
        lines = [f"Status: {receiver.state_text()}"]
        if receiver.status is not None and not receiver.owns_process():
            lines.append("This receiver was started outside Titans.")
        if receiver.message:
            lines.append(receiver.message)
        self.status.setText("\n".join(lines))
        self.start_button.setEnabled(not receiver.is_running())
        self.stop_button.setEnabled(receiver.owns_process() or receiver.is_retrying())
