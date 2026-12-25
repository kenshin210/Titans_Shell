"""Settings page for the Titans Cast Receiver."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from Application.core import titans_cast


class TitansCastSettingsWidget(QWidget):
    def __init__(self, shell):
        """Build the page: receiver name, start/stop, status and startup options."""
        super().__init__()
        self.shell = shell
        self.receiver = titans_cast.receiver_for(shell)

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
        self.autostart.setChecked(bool(shell.config.get("_titans_cast_autostart", False)))
        self.autostart.toggled.connect(self._autostart_toggled)
        layout.addWidget(self.autostart)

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
        self.receiver.changed.connect(self._receiver_changed)
        self._receiver_changed()
        self.receiver.refresh()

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
        self.stop_button.setEnabled(receiver.owns_process())
