"""Controller-friendly account and notification preference settings."""

from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QHBoxLayout,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from PyQt6 import sip
from PyQt6.QtCore import Qt

from Application.core.notification_system import NotificationCategory, NotificationManager
from Application.core.storage_manager import StorageManager
from Application.core.user_manager import UserManager, UserManagerError
from Application.ui.Settings.card_style import HINT_STYLE, SECTION_STYLE, TITLE_STYLE
from Application.ui.Settings.tab_style import tab_widget_stylesheet
from Application.ui.Settings.module_recovery import add_settings_tab


class UserSessionsSettingsWidget(QWidget):
    """Display local accounts and allow safe switching through system services."""

    def __init__(self, shell):
        """Build the accounts/sessions lists and action buttons, then load current data."""
        super().__init__()
        self.shell = shell
        self.user_manager = UserManager()

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        add_heading(
            layout, "Users & Sessions",
            "Create standard Linux accounts with administrator authorization. "
            "The display manager handles sign-in and switching.",
        )
        layout.addWidget(section_label("Local accounts"))
        self.accounts_list = QListWidget()
        self.accounts_list.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        layout.addWidget(self.accounts_list)

        layout.addWidget(section_label("Available login sessions"))
        self.sessions_list = QListWidget()
        self.sessions_list.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        layout.addWidget(self.sessions_list)

        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        layout.addWidget(self.refresh_button)

        self.activate_button = QPushButton("Switch to Selected Session")
        self.activate_button.clicked.connect(self.activate_selected_session)
        layout.addWidget(self.activate_button)

        self.greeter_button = QPushButton("Switch User / Sign In")
        self.greeter_button.clicked.connect(self.switch_to_login_screen)
        layout.addWidget(self.greeter_button)

        self.create_button = QPushButton("Create Standard User")
        self.create_button.clicked.connect(self.create_user)
        layout.addWidget(self.create_button)

        self.refresh()

    def create_user(self):
        """Prompt for new account details and create the user asynchronously.

        Collects username, display name and a confirmed password in a dialog,
        clears password fields immediately, and runs the privileged account
        creation off the UI thread with a completion callback.
        """
        dialog = QDialog(self)
        dialog.setWindowTitle("Create Standard User")
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        username = QLineEdit()
        name = QLineEdit()
        password = QLineEdit()
        confirmation = QLineEdit()
        password.setEchoMode(QLineEdit.EchoMode.Password)
        confirmation.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Username:", username)
        form.addRow("Display name:", name)
        form.addRow("Password:", password)
        form.addRow("Confirm password:", confirmation)
        layout.addLayout(form)
        layout.addWidget(QLabel("An administrator must authorize this action."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            password.clear()
            confirmation.clear()
            return
        secret = password.text()
        matches = secret == confirmation.text()
        password.clear()
        confirmation.clear()
        if not matches:
            QMessageBox.warning(self, "Create User", "Passwords do not match.")
            return
        account_name = username.text().strip()
        display_name = name.text().strip()
        self.create_button.setEnabled(False)
        self.status_label.setText("Waiting for administrator authorization...")

        def finished(result):
            """Re-enable the button, report the outcome, and refresh if the widget survives."""
            if not sip.isdeleted(self):
                self.create_button.setEnabled(True)
            if isinstance(result, Exception):
                QMessageBox.warning(self.shell, "Create User Failed", str(result))
            else:
                QMessageBox.information(self.shell, "Create User", "Standard user created.")
            if not sip.isdeleted(self):
                self.refresh()

        self.shell.run_async(
            lambda: self.user_manager.create_account(account_name, display_name, secret), finished,
        )

    def refresh(self):
        """Reload the local account and login session lists, updating the status text."""
        self.accounts_list.clear()
        self.sessions_list.clear()
        try:
            for account in self.user_manager.list_accounts():
                suffix = " (current user)" if account.is_current else ""
                item = QListWidgetItem(f"{account.display_name}  —  {account.username}{suffix}")
                item.setData(Qt.ItemDataRole.UserRole, account.username)
                self.accounts_list.addItem(item)
        except UserManagerError as error:
            self.status_label.setText(str(error))
            self.activate_button.setEnabled(False)
            return

        try:
            sessions = self.user_manager.list_sessions()
        except UserManagerError as error:
            self.status_label.setText(str(error))
            self.activate_button.setEnabled(False)
            return

        for session in sessions:
            location = session.seat if not session.terminal else f"{session.seat}, {session.terminal}"
            item = QListWidgetItem(f"{session.username}  —  session {session.session_id} ({location})")
            item.setData(Qt.ItemDataRole.UserRole, session.session_id)
            self.sessions_list.addItem(item)
        self.status_label.setText(
            f"{self.accounts_list.count()} local account(s), {len(sessions)} login session(s)."
        )
        self.activate_button.setEnabled(bool(sessions))

    def activate_selected_session(self):
        """Switch to the login session selected in the list, reporting any failure."""
        item = self.sessions_list.currentItem()
        if item is None:
            self.status_label.setText("Select an available session first.")
            return
        try:
            self.user_manager.activate_session(item.data(Qt.ItemDataRole.UserRole))
        except UserManagerError as error:
            QMessageBox.warning(self, "Session Switch Failed", str(error))
            self.refresh()
            return
        self.status_label.setText("Session switch requested.")

    def switch_to_login_screen(self):
        """Confirm with the user, then ask the display manager to show its greeter."""
        answer = QMessageBox.question(
            self,
            "Switch User",
            "The display manager will show its sign-in screen. Save work in open applications first.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.user_manager.switch_to_login_screen()
        except UserManagerError as error:
            QMessageBox.warning(self, "User Switching Unavailable", str(error))


def section_label(text):
    """Return a small heading inside a settings page."""
    label = QLabel(text)
    label.setStyleSheet(SECTION_STYLE)
    return label


def add_heading(layout, title, description):
    """Add the page title and description used by every settings page."""
    heading = QLabel(title)
    heading.setStyleSheet(TITLE_STYLE)
    layout.addWidget(heading)
    hint = QLabel(description)
    hint.setWordWrap(True)
    hint.setStyleSheet(HINT_STYLE)
    layout.addWidget(hint)


class NotificationSettingsWidget(QWidget):
    """Configure per-category notification delivery."""

    # Only what Titans really sends; KDE's own settings cover the rest.
    _CATEGORY_LABELS = {
        NotificationCategory.APP_NOTIFICATION.value: "Updates, missing packages and screen recordings",
        NotificationCategory.DEVICE.value: "Controller button changes for the Control Centre",
    }

    def __init__(self, shell):
        """Create a tick box per notification category reflecting saved preferences."""
        super().__init__()
        self.shell = shell
        self.notification_manager = NotificationManager()
        self.buttons = {}

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        add_heading(
            layout, "Notifications",
            "Choose which messages Titans sends to the desktop.",
        )
        for category, label in self._CATEGORY_LABELS.items():
            button = QCheckBox(label)
            button.setChecked(self.notification_manager.is_category_enabled(category))
            button.clicked.connect(
                lambda checked, value=category: self.set_category(value, checked)
            )
            self.buttons[category] = button
            layout.addWidget(button)
        layout.addStretch()

    def set_category(self, category, enabled):
        """Persist a category's enabled state, reverting the tick if saving fails."""
        try:
            self.notification_manager.set_category_enabled(category, enabled)
        except (OSError, ValueError) as error:
            self.buttons[category].setChecked(not enabled)
            QMessageBox.warning(self, "Notification Preference Not Saved", str(error))
            return


class StorageOverviewWidget(QWidget):
    """Display disks and offer UDisks-authorized mount/eject operations."""

    def __init__(self, shell):
        """Lay out the storage list with mount/eject/refresh controls and load devices."""
        super().__init__()
        self.storage_manager = StorageManager()
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        add_heading(layout, "Storage", "Storage devices and mounted filesystems.")
        self.items = QListWidget()
        self.items.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(self.items)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        controls = QHBoxLayout()
        self.mount_button = QPushButton("Mount Selected Volume")
        self.mount_button.clicked.connect(self.mount_or_unmount_selected)
        controls.addWidget(self.mount_button)
        self.eject_button = QPushButton("Eject Selected Device")
        self.eject_button.clicked.connect(self.eject_selected)
        controls.addWidget(self.eject_button)
        layout.addLayout(controls)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        layout.addWidget(self.refresh_button)
        self.refresh()
        self._selection_changed()

    @staticmethod
    def _format_size(value):
        """Render a byte count using binary units from B up to TiB."""
        size = float(value)
        for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
            if size < 1024 or unit == "TiB":
                return f"{size:.1f} {unit}"
            size /= 1024

    def refresh(self):
        """Repopulate the list with current disks and volumes.

        Stores each entry's kind, device path and capability flags as item
        data so the mount/eject controls can act on the selection.
        """
        self.items.clear()
        disk_ok, disks = self.storage_manager.list_disks()
        volume_ok, volumes = self.storage_manager.list_volumes()
        if disk_ok:
            for disk in disks:
                details = f"{disk.path} — {self._format_size(disk.size)}"
                if disk.is_removable:
                    details += " (removable)"
                item = QListWidgetItem(details)
                item.setData(Qt.ItemDataRole.UserRole, {
                    "kind": "disk",
                    "device": disk.path,
                    "removable": disk.is_removable,
                })
                self.items.addItem(item)
        if volume_ok:
            for volume in volumes:
                mount_state = ", ".join(volume.mount_points) if volume.mount_points else "not mounted"
                details = (
                    f"{volume.path} — {self._format_size(volume.size)} "
                    f"({volume.filesystem or 'no filesystem'}, {mount_state})"
                )
                item = QListWidgetItem(details)
                item.setData(Qt.ItemDataRole.UserRole, {
                    "kind": "volume",
                    "device": volume.path,
                    "parent_device": volume.parent_device,
                    "mounted": bool(volume.mount_points),
                    "mountable": bool(volume.filesystem),
                    "removable": volume.is_removable,
                })
                self.items.addItem(item)
        failures = []
        if not disk_ok:
            failures.append("Disk enumeration failed")
        if not volume_ok:
            failures.append("Volume enumeration failed")
        self.status_label.setText("; ".join(failures) if failures else "Storage information is current.")
        self._selection_changed()

    def _selected_data(self):
        """Return the data dict attached to the selected storage item, or None."""
        item = self.items.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _selection_changed(self):
        """Update the mount/eject buttons to match what the selected item supports."""
        data = self._selected_data()
        is_volume = bool(data and data.get("kind") == "volume")
        mounted = bool(is_volume and data.get("mounted"))
        self.mount_button.setText("Unmount Selected Volume" if mounted else "Mount Selected Volume")
        self.mount_button.setEnabled(
            bool(is_volume and (mounted or data.get("mountable")))
        )
        self.eject_button.setEnabled(bool(data and data.get("removable")))

    def mount_or_unmount_selected(self):
        """Mount the selected volume, or unmount it after confirmation when mounted."""
        data = self._selected_data()
        if not data or data.get("kind") != "volume":
            return
        if data.get("mounted"):
            answer = QMessageBox.question(
                self,
                "Unmount Volume",
                "Close files on this volume before unmounting it.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            success, message = self.storage_manager.unmount_device(data["device"])
        else:
            success, message = self.storage_manager.mount_device(data["device"])
        self.status_label.setText(message)
        if not success:
            QMessageBox.warning(self, "Storage Operation Failed", message)
            return
        self.refresh()

    def eject_selected(self):
        """Safely power off the selected removable device after user confirmation."""
        data = self._selected_data()
        if not data or not data.get("removable"):
            return
        device = data.get("parent_device") or data["device"]
        answer = QMessageBox.question(
            self,
            "Eject Device",
            f"Safely power off {device}? Its volumes must be unmounted first.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        success, message = self.storage_manager.eject_device(device)
        self.status_label.setText(message)
        if not success:
            QMessageBox.warning(self, "Eject Failed", message)
            return
        self.refresh()


class UserSessionsTabs(QTabWidget):
    """Keep user and session settings reachable through controller tabs."""

    def __init__(self, shell):
        """Apply the shell theme and register the Users & Sessions settings tab."""
        super().__init__()
        theme_color = shell.get_theme_color() if hasattr(shell, "get_theme_color") else "#DC143C"
        self.setStyleSheet(tab_widget_stylesheet(theme_color))
        add_settings_tab(
            self, "Users & Sessions", "users_sessions",
            lambda: UserSessionsSettingsWidget(shell),
        )
