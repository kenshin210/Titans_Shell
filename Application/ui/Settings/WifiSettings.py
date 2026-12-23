import re
import shutil

from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from PyQt6.QtCore import Qt

from Application.styles import load_stylesheet
from Application.ui.Settings.AsyncTask import TaskRunnerMixin, command_error, run_command
from Application.ui.Settings.Logger import log_info, log_warning


def split_terse(line):
    """Split an nmcli terse (-t) line on unescaped colons."""
    fields = re.split(r"(?<!\\):", line)
    return [field.replace("\\:", ":").replace("\\\\", "\\") for field in fields]


class WifiSettingsWidget(QWidget, TaskRunnerMixin):
    def __init__(self, shell):
        """Build the Wi-Fi settings page and start the initial refresh.

        Locates nmcli, assembles the quick-connect, available, and saved
        network cards, then kicks off an async refresh of radio state,
        saved connections, and nearby networks.
        """
        super().__init__()
        self.shell = shell
        self.setObjectName("soundDisplaySettings")
        self.setStyleSheet(load_stylesheet(theme_color=shell.get_theme_color()))
        self.nmcli = shutil.which("nmcli")
        self.wifi_device = None
        self.wifi_devices = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 10, 0)
        layout.setSpacing(12)

        title = QLabel("Wi-Fi")
        title.setObjectName("soundDisplayTitle")
        layout.addWidget(title)

        self.status = QLabel()
        self.status.setObjectName("soundDisplayStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        layout.addWidget(self._build_quick_card())
        layout.addWidget(self._build_available_card(), stretch=1)
        layout.addWidget(self._build_saved_card(), stretch=1)

        self.refresh_all()

    def _make_button(self, text, handler):
        """Create a styled push button wired to the given click handler."""
        button = QPushButton(text)
        button.setObjectName("soundDisplayButton")
        button.clicked.connect(handler)
        return button

    def _build_quick_card(self):
        """Build the Quick Connect card with the saved-network combo and buttons."""
        card = QFrame()
        card.setObjectName("soundDisplayCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)

        heading = QLabel("Quick Connect")
        heading.setObjectName("soundDisplaySectionTitle")
        card_layout.addWidget(heading)

        row = QHBoxLayout()
        self.quick_combo = QComboBox()
        self.quick_combo.setObjectName("soundDisplayControl")
        self.quick_combo.setPlaceholderText("No saved networks")
        self.quick_button = self._make_button("Quick Connect", self.quick_connect_selected)
        self.phone_button = self._make_button("Set Up with Phone", self.phone_setup)
        row.addWidget(self.quick_combo, stretch=1)
        row.addWidget(self.quick_button)
        row.addWidget(self.phone_button)
        card_layout.addLayout(row)

        hint = QLabel("Reconnect to a saved network in one step. Select or double-click any network below to connect.")
        hint.setObjectName("soundDisplayStatus")
        hint.setWordWrap(True)
        card_layout.addWidget(hint)
        return card

    def _build_available_card(self):
        """Build the Available Networks card with scan/connect controls."""
        card = QFrame()
        card.setObjectName("soundDisplayCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)

        heading = QLabel("Available Networks")
        heading.setObjectName("soundDisplaySectionTitle")
        card_layout.addWidget(heading)

        self.network_list = QListWidget()
        self.network_list.setObjectName("connectivityList")
        self.network_list.itemActivated.connect(self._connect_item)
        card_layout.addWidget(self.network_list, stretch=1)

        self.password_input = QLineEdit()
        self.password_input.setPlaceholderText("Password (leave empty for open or saved networks)")
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        card_layout.addWidget(self.password_input)

        actions = QHBoxLayout()
        self.scan_button = self._make_button("Scan", self.scan_networks)
        self.connect_button = self._make_button("Connect", self.connect_selected)
        self.disconnect_button = self._make_button("Disconnect", self.disconnect_current)
        self.radio_button = self._make_button("Turn Wi-Fi Off", self.toggle_radio)
        for button in (self.scan_button, self.connect_button, self.disconnect_button, self.radio_button):
            actions.addWidget(button)
        actions.addStretch()
        card_layout.addLayout(actions)
        return card

    def _build_saved_card(self):
        """Build the Saved Networks card with forget and refresh actions."""
        card = QFrame()
        card.setObjectName("soundDisplayCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)

        heading = QLabel("Saved Networks")
        heading.setObjectName("soundDisplaySectionTitle")
        card_layout.addWidget(heading)

        self.saved_list = QListWidget()
        self.saved_list.setObjectName("connectivityList")
        self.saved_list.itemActivated.connect(self._quick_connect_item)
        card_layout.addWidget(self.saved_list, stretch=1)

        actions = QHBoxLayout()
        actions.addWidget(self._make_button("Forget Network", self.forget_selected))
        actions.addWidget(self._make_button("Refresh", self.refresh_saved))
        actions.addStretch()
        card_layout.addLayout(actions)
        return card

    def _set_controls_enabled(self, enabled):
        """Enable or disable every interactive Wi-Fi control at once."""
        for widget in (
            self.network_list, self.saved_list, self.password_input, self.scan_button,
            self.quick_combo, self.quick_button, self.phone_button,
            self.connect_button, self.disconnect_button, self.radio_button,
        ):
            widget.setEnabled(enabled)

    def refresh_all(self):
        """Refresh radio state, saved networks, and the scan, or disable the page without nmcli."""
        if not self.nmcli:
            self.status.setText("Wi-Fi controls unavailable: NetworkManager (nmcli) was not found.")
            self._set_controls_enabled(False)
            return
        self.refresh_radio()
        self.refresh_saved()
        self.scan_networks()

    def refresh_radio(self):
        """Asynchronously query Wi-Fi radio power and detect Wi-Fi adapters.

        Updates the radio toggle label, records the available Wi-Fi devices,
        and enables or disables the controls based on adapter presence.
        """
        def work():
            """Run nmcli to fetch radio state and the device list."""
            radio = run_command([self.nmcli, "radio", "wifi"])
            devices = run_command([self.nmcli, "-t", "-f", "DEVICE,TYPE,STATE", "device"])
            return radio, devices

        def done(result):
            """Apply the radio/device query results to the UI."""
            if isinstance(result, Exception):
                self.status.setText(f"Could not query Wi-Fi state: {result}")
                return
            radio, devices = result
            enabled = radio.stdout.strip().lower() == "enabled"
            self.radio_button.setText("Turn Wi-Fi Off" if enabled else "Turn Wi-Fi On")
            self.wifi_device = None
            self.wifi_devices = []
            for line in devices.stdout.splitlines():
                fields = split_terse(line)
                if len(fields) >= 3 and fields[1] == "wifi":
                    self.wifi_devices.append(fields[0])
            if self.wifi_devices:
                self.wifi_device = self.wifi_devices[0]
            if self.wifi_device is None:
                self.status.setText("No Wi-Fi adapter was detected.")
                self._set_controls_enabled(False)
            else:
                self._set_controls_enabled(True)
                self.status.setText("Wi-Fi is on." if enabled else "Wi-Fi is turned off.")

        self.run_async(work, done)

    def phone_setup(self):
        """Open the phone-assisted Wi-Fi setup dialog.

        Reuses an already-open dialog, refuses to start while another setup
        is in progress, and warns if the optional qrcode/dbus-next packages
        required for phone setup are missing.
        """
        dialog = getattr(self, "_phone_dialog", None)
        if dialog is not None and dialog.isVisible():
            dialog.raise_()
            dialog.activateWindow()
            return
        if getattr(self.shell, "_phone_wifi_in_progress", False):
            self.status.setText("Phone setup is still running or stopping.")
            return
        try:
            from Application.ui.Settings.PhoneWifiSetup import PhoneWifiDialog
        except ModuleNotFoundError as error:
            if error.name not in {"qrcode", "dbus_next"}:
                raise
            log_warning(f"Phone Wi-Fi setup unavailable: missing {error.name}.")
            QMessageBox.warning(
                self, "Phone Wi-Fi Setup Unavailable",
                "Phone setup requires the qrcode and dbus-next Python packages. "
                "Install them in the Python environment used to launch Titans, or rerun "
                "the Arch shell dependency installer and start Titans with "
                ".venv/bin/python shell.py.",
            )
            return
        self._phone_dialog = PhoneWifiDialog(
            self.shell, self.wifi_devices, self.nmcli, self.refresh_all, self,
        )
        self._phone_dialog.show()

    def scan_networks(self):
        """Rescan for nearby Wi-Fi networks and repopulate the available list.

        Runs an nmcli rescan asynchronously, deduplicates SSIDs, and shows
        signal strength, security, and connection state for each network.
        """
        if not self.nmcli:
            return
        self.status.setText("Scanning for networks...")
        self.scan_button.setEnabled(False)

        def work():
            """Run the nmcli Wi-Fi rescan and list command."""
            return run_command(
                [self.nmcli, "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY",
                 "device", "wifi", "list", "--rescan", "yes"],
                timeout=20,
            )

        def done(result):
            """Fill the network list from the scan output or report failure."""
            self.scan_button.setEnabled(self.wifi_device is not None)
            self.network_list.clear()
            if isinstance(result, Exception) or result.returncode != 0:
                self.status.setText(
                    f"Scan failed: {result if isinstance(result, Exception) else command_error(result)}"
                )
                return
            seen = set()
            for line in result.stdout.splitlines():
                fields = split_terse(line)
                if len(fields) < 4 or not fields[1] or fields[1] in seen:
                    continue
                in_use, ssid, signal, security = fields[0], fields[1], fields[2], fields[3]
                seen.add(ssid)
                connected = " ✔ connected" if in_use.strip() == "*" else ""
                lock = security if security and security != "--" else "open"
                item = QListWidgetItem(f"{ssid}  —  {signal}%  ({lock}){connected}")
                item.setData(Qt.ItemDataRole.UserRole, (ssid, lock != "open"))
                self.network_list.addItem(item)
            self.status.setText(f"Found {self.network_list.count()} network(s).")

        self.run_async(work, done)

    def refresh_saved(self):
        """Reload the saved Wi-Fi connections into the list and quick-connect combo."""
        if not self.nmcli:
            return

        def work():
            """List all NetworkManager connection profiles."""
            return run_command([self.nmcli, "-t", "-f", "NAME,UUID,TYPE", "connection", "show"])

        def done(result):
            """Repopulate the saved list and combo with Wi-Fi profiles only."""
            self.saved_list.clear()
            self.quick_combo.clear()
            if isinstance(result, Exception) or result.returncode != 0:
                return
            for line in result.stdout.splitlines():
                fields = split_terse(line)
                if len(fields) >= 3 and fields[2] == "802-11-wireless":
                    item = QListWidgetItem(fields[0])
                    item.setData(Qt.ItemDataRole.UserRole, (fields[0], fields[1]))
                    self.saved_list.addItem(item)
                    self.quick_combo.addItem(fields[0], (fields[0], fields[1]))

        self.run_async(work, done)

    def quick_connect_selected(self):
        """Quick connect to the saved network chosen in the combo box."""
        network = self.quick_combo.currentData()
        if network is None:
            self.status.setText("There are no saved networks to quick connect to.")
            return
        self.quick_connect(*network)

    def _quick_connect_item(self, item):
        """Quick connect to the activated saved network item."""
        self.quick_connect(*item.data(Qt.ItemDataRole.UserRole))

    def _connect_item(self, item):
        """Select the activated available network and connect to it."""
        self.network_list.setCurrentItem(item)
        self.connect_selected()

    def quick_connect(self, name, uuid):
        """Bring up a saved connection by UUID and report the outcome."""
        self.status.setText(f"Connecting to {name}...")
        self.quick_button.setEnabled(False)

        def work():
            """Activate the saved connection via nmcli."""
            return run_command([self.nmcli, "connection", "up", "uuid", uuid], timeout=45)

        def done(result):
            """Show the quick-connect result and rescan on success."""
            self.quick_button.setEnabled(True)
            if isinstance(result, Exception) or result.returncode != 0:
                details = result if isinstance(result, Exception) else command_error(result)
                log_warning(f"Quick connect to {name} failed: {details}")
                self.status.setText(f"Could not connect to {name}: {details}")
                return
            log_info(f"Quick connected to Wi-Fi network {name}.")
            self.status.setText(f"Connected to {name}.")
            self.scan_networks()

        self.run_async(work, done)

    def connect_selected(self):
        """Connect to the highlighted available network with the entered password.

        Passes any password to nmcli over stdin so it never appears in the
        process list, then clears the field and refreshes on success.
        """
        item = self.network_list.currentItem()
        if item is None:
            self.status.setText("Select a network to connect to.")
            return
        ssid, _secured = item.data(Qt.ItemDataRole.UserRole)
        password = self.password_input.text()
        self.status.setText(f"Connecting to {ssid}...")
        self.connect_button.setEnabled(False)

        def work():
            """Connect to the SSID, supplying the password on stdin."""
            # --ask reads the password from stdin so it never appears in the process list.
            return run_command(
                [self.nmcli, "--ask", "device", "wifi", "connect", ssid],
                timeout=45,
                input_text=f"{password}\n" if password else "\n",
            )

        def done(result):
            """Report the connection result and refresh lists on success."""
            self.connect_button.setEnabled(True)
            if isinstance(result, Exception) or result.returncode != 0:
                details = result if isinstance(result, Exception) else command_error(result)
                log_warning(f"Wi-Fi connection to {ssid} failed: {details}")
                self.status.setText(f"Could not connect to {ssid}: {details}")
                return
            log_info(f"Connected to Wi-Fi network {ssid}.")
            self.password_input.clear()
            self.status.setText(f"Connected to {ssid}.")
            self.refresh_saved()
            self.scan_networks()

        self.run_async(work, done)

    def disconnect_current(self):
        """Disconnect the active Wi-Fi device and rescan afterwards."""
        if not self.wifi_device:
            return

        def work():
            """Disconnect the Wi-Fi device via nmcli."""
            return run_command([self.nmcli, "device", "disconnect", self.wifi_device], timeout=20)

        def done(result):
            """Show the disconnect result and rescan on success."""
            if isinstance(result, Exception) or result.returncode != 0:
                details = result if isinstance(result, Exception) else command_error(result)
                self.status.setText(f"Could not disconnect: {details}")
                return
            self.status.setText("Disconnected.")
            self.scan_networks()

        self.run_async(work, done)

    def toggle_radio(self):
        """Toggle Wi-Fi radio power based on the current button label."""
        turn_on = self.radio_button.text().endswith("On")

        def work():
            """Switch the Wi-Fi radio on or off via nmcli."""
            return run_command([self.nmcli, "radio", "wifi", "on" if turn_on else "off"])

        def done(result):
            """Refresh everything after the radio change or report failure."""
            if isinstance(result, Exception) or result.returncode != 0:
                details = result if isinstance(result, Exception) else command_error(result)
                self.status.setText(f"Could not change Wi-Fi power: {details}")
                return
            self.refresh_all()

        self.run_async(work, done)

    def forget_selected(self):
        """Delete the selected saved network after user confirmation."""
        item = self.saved_list.currentItem()
        if item is None:
            self.status.setText("Select a saved network to forget.")
            return
        name, uuid = item.data(Qt.ItemDataRole.UserRole)
        answer = QMessageBox.question(
            self, "Forget network", f"Forget the saved network '{name}'?"
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        def work():
            """Delete the saved connection profile via nmcli."""
            return run_command([self.nmcli, "connection", "delete", "uuid", uuid])

        def done(result):
            """Report the deletion result and refresh the saved list."""
            if isinstance(result, Exception) or result.returncode != 0:
                details = result if isinstance(result, Exception) else command_error(result)
                self.status.setText(f"Could not forget {name}: {details}")
                return
            self.status.setText(f"Forgot {name}.")
            self.refresh_saved()

        self.run_async(work, done)
