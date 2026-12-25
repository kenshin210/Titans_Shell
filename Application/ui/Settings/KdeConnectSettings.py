"""Settings page for phones and PCs connected with KDE Connect."""

from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
    QVBoxLayout, QWidget,
)

from Application.core import kde_connect
from Application.styles import load_stylesheet
from Application.ui.dialogs.file_picker import ControllerFileDialog
from Application.ui.dialogs.themed_message_box import ThemedMessageBox
from Application.ui.Settings.AsyncTask import TaskRunnerMixin
from Application.ui.Settings.DebugLogging import log_info, log_warning

REFRESH_MS = 10_000


class KdeConnectSettingsWidget(QWidget, TaskRunnerMixin):
    def __init__(self, shell):
        """Build the device list and the actions for the selected device."""
        super().__init__()
        self.shell = shell
        self.devices = {}
        self._loading = self._load_again = False
        self.setObjectName("soundDisplaySettings")
        self.setStyleSheet(load_stylesheet(theme_color=shell.get_theme_color()))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 10, 0)
        layout.setSpacing(12)
        title = QLabel("KDE Connect")
        title.setObjectName("soundDisplayTitle")
        layout.addWidget(title)
        intro = QLabel(
            "Install the KDE Connect app on your phone and connect it to the same network as this PC. "
            "A paired phone can act as a touchpad, keyboard and media remote, and exchange files with this PC."
        )
        intro.setObjectName("soundDisplayStatus")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.name_label = self._plain_label()
        layout.addWidget(self.name_label)
        self.status = self._plain_label()
        layout.addWidget(self.status)

        card = QFrame()
        card.setObjectName("soundDisplayCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        header = QHBoxLayout()
        heading = QLabel("Devices")
        heading.setObjectName("soundDisplaySectionTitle")
        header.addWidget(heading)
        header.addStretch()
        self.search_button = self._make_button("Search Again", self.search)
        header.addWidget(self.search_button)
        card_layout.addLayout(header)
        self.device_list = QListWidget()
        self.device_list.setObjectName("connectivityList")
        self.device_list.currentItemChanged.connect(lambda *_: self._update_buttons())
        card_layout.addWidget(self.device_list, stretch=1)

        self.pair_button = self._make_button("Pair", self.pair_or_accept)
        self.unpair_button = self._make_button("Unpair", self.unpair_or_reject)
        self.ring_button = self._make_button("Ring", lambda: self.act("ring", kde_connect.ring, "is ringing"))
        self.ping_button = self._make_button("Send Ping", lambda: self.act("ping", kde_connect.ping, "got a ping"))
        self.file_button = self._make_button("Send File", self.send_file)
        self.clipboard_button = self._make_button(
            "Send Clipboard", lambda: self.act("send the clipboard to", kde_connect.send_clipboard, "got the clipboard"))
        actions = QGridLayout()
        for index, button in enumerate((
            self.pair_button, self.unpair_button, self.ring_button,
            self.ping_button, self.file_button, self.clipboard_button,
        )):
            actions.addWidget(button, index // 3, index % 3)
        card_layout.addLayout(actions)
        layout.addWidget(card, stretch=1)

        help_text = QLabel(
            "Phone not listed? Open the KDE Connect app on it and pull down to refresh. "
            "A firewall must allow TCP and UDP ports 1714 to 1764."
        )
        help_text.setObjectName("soundDisplayStatus")
        help_text.setWordWrap(True)
        layout.addWidget(help_text)

        self._update_buttons()
        watcher = getattr(shell, "kde_connect_watcher", None)
        if watcher is not None:
            watcher.changed.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.refresh() if self.isVisible() else None)
        self.timer.start(REFRESH_MS)
        self.refresh()

    def _plain_label(self):
        """Status label; device names are never treated as rich text."""
        label = QLabel()
        label.setObjectName("soundDisplayStatus")
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        return label

    def _make_button(self, text, handler):
        button = QPushButton(text)
        button.setObjectName("soundDisplayButton")
        button.clicked.connect(lambda _checked=False: handler())
        return button

    # ----- device list ------------------------------------------------------
    def refresh(self):
        """Reload the devices in the background."""
        if self._loading:
            self._load_again = True
            return
        self._loading = True
        self.run_async(lambda: (kde_connect.announced_name(), kde_connect.list_devices()), self._show_devices)

    def _show_devices(self, result):
        self._loading = False
        if self._load_again:
            self._load_again = False
            QTimer.singleShot(0, self.refresh)
        if isinstance(result, Exception):
            log_warning(f"KDE Connect devices could not be read: {result}")
            self.status.setText(f"KDE Connect is not answering: {result}")
            return
        name, devices = result
        self.name_label.setText(f"This PC is shown as: {name}")
        selected = self.selected()
        self.devices = {device.id: device for device in devices}
        self.device_list.blockSignals(True)
        self.device_list.clear()
        for device in devices:
            item = QListWidgetItem(f"{device.icon}  {device.name}   ·   {device.state_text()}")
            item.setData(Qt.ItemDataRole.UserRole, device.id)
            self.device_list.addItem(item)
            if selected is not None and device.id == selected.id:
                self.device_list.setCurrentItem(item)
        if self.device_list.currentRow() < 0 and devices:
            self.device_list.setCurrentRow(0)
        self.device_list.blockSignals(False)
        now = self.selected()
        if selected is not None and selected.waiting and now is not None and now.id == selected.id and now.paired:
            self.status.setText(f"Paired with {now.name}.")
        if not devices:
            self.status.setText("No devices found yet.")
        elif self.status.text() == "No devices found yet." or self.status.text().startswith("KDE Connect is not answering"):
            self.status.clear()
        self._update_buttons()

    def selected(self):
        """The selected device, or None."""
        item = self.device_list.currentItem()
        return self.devices.get(item.data(Qt.ItemDataRole.UserRole)) if item is not None else None

    def _update_buttons(self):
        """Offer only what the selected device can do right now."""
        device = self.selected()
        reachable = device is not None and device.reachable
        usable = reachable and device.paired
        wants, waiting = (device.wants_pairing, device.waiting) if device else (False, False)
        self.pair_button.setText("Accept Pairing" if wants else "Pair")
        self.pair_button.setEnabled(reachable and not device.paired and not waiting)
        self.unpair_button.setText("Reject Pairing" if wants else "Cancel Request" if waiting else "Unpair")
        self.unpair_button.setEnabled(device is not None and (device.paired or wants or waiting))
        for button in (self.ring_button, self.ping_button, self.file_button, self.clipboard_button):
            button.setEnabled(usable)

    # ----- actions ------------------------------------------------------------
    def _run(self, work, description, success):
        """Run a KDE Connect call in the background and report the result."""
        def finish(result):
            if isinstance(result, Exception):
                log_warning(f"KDE Connect could not {description}: {result}")
                self.status.setText(f"Could not {description}: {result}")
            else:
                log_info(f"KDE Connect: {success}")
                self.status.setText(success)
            self.refresh()
        self.run_async(work, finish)

    def act(self, verb, function, done):
        """Run a one-device action such as ring or ping."""
        device = self.selected()
        if device is not None:
            self._run(lambda: function(device.id), f"{verb} {device.name}", f"{device.name} {done}.")

    def search(self):
        self._run(kde_connect.search, "search for devices", "Searching the network for devices...")

    def pair_or_accept(self):
        device = self.selected()
        if device is None:
            return
        if device.wants_pairing:
            self._run(lambda: kde_connect.accept(device.id), f"pair with {device.name}", f"Paired with {device.name}.")
        else:
            self._run(lambda: kde_connect.pair(device.id), f"pair with {device.name}",
                      f"Asked {device.name} to pair. Accept the request on that device.")

    def unpair_or_reject(self):
        device = self.selected()
        if device is None:
            return
        if not device.paired:
            self._run(lambda: kde_connect.reject(device.id), f"cancel pairing with {device.name}",
                      f"Pairing with {device.name} was cancelled.")
            return
        dialog = ThemedMessageBox(
            self.shell, title="Unpair Device", message=f"Unpair {device.name}?", theme_color=self.shell.get_theme_color())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._run(lambda: kde_connect.unpair(device.id), f"unpair {device.name}", f"{device.name} was unpaired.")

    def send_file(self):
        device = self.selected()
        if device is None:
            return
        path, _filter = ControllerFileDialog.get_open_file_name(self, f"Send a file to {device.name}", str(Path.home()))
        if path:
            self._run(lambda: kde_connect.send_file(device.id, path), f"send the file to {device.name}",
                      f"Sending {Path(path).name} to {device.name}.")
