"""
Notification Inbox Widget for Titans Shell Settings UI.

Displays notification history with filtering by application and read status.
"""

from datetime import datetime

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget,
    QListWidgetItem, QComboBox, QMessageBox
)
from PyQt6.QtCore import QSize, Qt

from Application.core.notification_history import NotificationHistoryManager
from Application.ui.Settings.DebugLogging import log_info, log_error

ALL_APPS = "All applications"


def plain_label(text):
    """Return a label that shows text from other programs literally, never as markup."""
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def time_text(timestamp):
    """Write a stored timestamp the way it is read: the time today, else the date and time."""
    try:
        moment = datetime.fromisoformat(timestamp)
    except ValueError:
        return timestamp
    if moment.date() == datetime.now().date():
        return moment.strftime("Today %H:%M")
    return moment.strftime("%d %b %Y %H:%M")


class NotificationItemWidget(QWidget):
    """Widget representing a single notification in the list."""

    def __init__(self, notification, parent=None):
        """Render one notification: title with read indicator, body text, and
        a metadata row with source app and time."""
        super().__init__(parent)
        self.notification = notification

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)

        # Title with read status indicator
        title_layout = QHBoxLayout()
        title_label = plain_label(notification.title)
        title_label.setWordWrap(True)
        title_label.setStyleSheet("font-weight: bold; color: #ffffff; font-size: 15px;")
        title_layout.addWidget(title_label, stretch=1)

        if notification.read:
            status_label = QLabel("✓")
            status_label.setStyleSheet("color: #90EE90;")
        else:
            status_label = QLabel("●")
            status_label.setStyleSheet("color: #FFD700;")

        title_layout.addWidget(status_label)
        layout.addLayout(title_layout)

        # Body text
        body_label = plain_label(notification.body)
        body_label.setStyleSheet("color: #cccccc; font-size: 14px;")
        body_label.setWordWrap(True)
        layout.addWidget(body_label)

        # Metadata row (app, time)
        meta_layout = QHBoxLayout()

        if notification.app_name:
            app_label = plain_label(notification.app_name)
            app_label.setStyleSheet("color: #999999; font-size: 12px;")
            meta_layout.addWidget(app_label)

        meta_layout.addStretch()

        time_label = QLabel(time_text(notification.timestamp))
        time_label.setStyleSheet("color: #999999; font-size: 12px;")
        meta_layout.addWidget(time_label)

        layout.addLayout(meta_layout)

        self.setStyleSheet("""
            NotificationItemWidget {
                background-color: #222222;
                border: 1px solid #444444;
                border-radius: 4px;
                margin: 4px;
            }
            NotificationItemWidget:hover {
                background-color: #2a2a2a;
                border: 1px solid #555555;
            }
        """)


class NotificationInboxWidget(QWidget):
    """Notification inbox display and management widget for Settings."""

    def __init__(self, shell, parent=None):
        """Build the Notification History settings page with application
        and unread filters and the notification list, backed by the
        NotificationHistoryManager."""
        super().__init__(parent)
        self.shell = shell
        self.notification_manager = NotificationHistoryManager()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        # Header
        header = QLabel("Notification History")
        header.setStyleSheet("font-size: 24px; font-weight: bold; color: #ffffff;")
        layout.addWidget(header)

        # Info label
        self.info_label = QLabel()
        self.info_label.setStyleSheet("color: #aaaaaa; font-size: 14px;")
        layout.addWidget(self.info_label)

        # Filter controls
        filter_layout = QHBoxLayout()
        filter_layout.setSpacing(10)

        filter_label = QLabel("Show:")
        filter_label.setStyleSheet("color: #ffffff;")
        filter_layout.addWidget(filter_label)

        self.app_filter = QComboBox()
        self.app_filter.setMinimumWidth(260)
        self.app_filter.addItem(ALL_APPS)
        self.app_filter.currentTextChanged.connect(lambda _text: self.refresh_notifications())
        filter_layout.addWidget(self.app_filter)

        self.unread_only_check = QPushButton("Unread Only")
        self.unread_only_check.setCheckable(True)
        self.unread_only_check.clicked.connect(lambda _checked: self.refresh_notifications())
        filter_layout.addWidget(self.unread_only_check)

        filter_layout.addStretch()

        layout.addLayout(filter_layout)

        # Notifications list
        self.notifications_list = QListWidget()
        self.notifications_list.setMinimumHeight(300)
        self.notifications_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.notifications_list.itemSelectionChanged.connect(
            self.on_notification_selection_changed
        )
        layout.addWidget(self.notifications_list)

        # Action buttons
        button_layout = QHBoxLayout()
        button_layout.setSpacing(10)

        self.mark_read_button = QPushButton("Mark as Read")
        self.mark_read_button.setEnabled(False)
        self.mark_read_button.clicked.connect(self.mark_selected_as_read)
        button_layout.addWidget(self.mark_read_button)

        self.mark_all_read_button = QPushButton("Mark All as Read")
        self.mark_all_read_button.clicked.connect(self.mark_all_as_read)
        button_layout.addWidget(self.mark_all_read_button)

        button_layout.addStretch()

        self.delete_button = QPushButton("Delete Selected")
        self.delete_button.setEnabled(False)
        self.delete_button.setStyleSheet("""
            QPushButton {
                background-color: #8B0000;
                color: #ffffff;
                border: 1px solid #A00000;
                border-radius: 4px;
                padding: 8px 15px;
            }
            QPushButton:hover:!pressed {
                background-color: #A00000;
            }
            QPushButton:disabled {
                color: #666666;
                background-color: #222222;
            }
        """)
        self.delete_button.clicked.connect(self.delete_selected)
        button_layout.addWidget(self.delete_button)

        self.clear_all_button = QPushButton("Clear All")
        self.clear_all_button.setStyleSheet("""
            QPushButton {
                background-color: #8B0000;
                color: #ffffff;
                border: 1px solid #A00000;
                border-radius: 4px;
                padding: 8px 15px;
            }
            QPushButton:hover:!pressed {
                background-color: #A00000;
            }
        """)
        self.clear_all_button.clicked.connect(self.clear_all_notifications)
        button_layout.addWidget(self.clear_all_button)

        layout.addLayout(button_layout)

        self.selected_notification = None
        self.refresh_notifications()
        monitor = getattr(shell, "notification_monitor", None)
        if monitor is not None:
            monitor.changed.connect(self._on_new_notification)

    def refresh_notifications(self):
        """Refresh the list based on the filters, keeping the selection and scroll position."""
        selected, scroll = self.selected_notification, self.notifications_list.verticalScrollBar().value()

        # Update the application filter first: the chosen one may be gone.
        current_app = self.app_filter.currentText()
        self.app_filter.blockSignals(True)
        self.app_filter.clear()
        self.app_filter.addItem(ALL_APPS)
        self.app_filter.addItems(self.notification_manager.get_app_names())
        self.app_filter.setCurrentIndex(max(self.app_filter.findText(current_app), 0))
        self.app_filter.blockSignals(False)

        notifications = self.notification_manager.get_notifications(
            app_name=self.app_filter.currentText() if self.app_filter.currentIndex() > 0 else None,
            unread_only=self.unread_only_check.isChecked(),
        )

        total = self.notification_manager.get_total_count()
        unread = self.notification_manager.get_unread_count()
        collecting = getattr(getattr(self.shell, "notification_monitor", None), "running", False)
        self.info_label.setText(
            f"Total: {total} | Unread: {unread} | "
            + ("Collecting the notifications KDE shows." if collecting
               else "New notifications are not being collected.")
        )

        self.notifications_list.blockSignals(True)
        self.notifications_list.clear()
        self.selected_notification = None
        for notification in notifications:
            item = QListWidgetItem(self.notifications_list)
            widget = NotificationItemWidget(notification, self.notifications_list)
            item.setData(Qt.ItemDataRole.UserRole, notification.id)
            self.notifications_list.setItemWidget(item, widget)
            if notification.id == selected:
                self.notifications_list.setCurrentItem(item)
                self.selected_notification = selected
        self.notifications_list.blockSignals(False)
        self._fit_items()
        self.notifications_list.verticalScrollBar().setValue(scroll)
        self.update_button_states()

    def _fit_items(self):
        """Give each entry the height its wrapped text needs at the current width."""
        width = self.notifications_list.viewport().width()
        for row in range(self.notifications_list.count()):
            item = self.notifications_list.item(row)
            widget = self.notifications_list.itemWidget(item)
            height = max(widget.heightForWidth(width), widget.sizeHint().height())
            item.setSizeHint(QSize(0, height + 8))

    def resizeEvent(self, event):
        """Fit the entries again when the list gets another width."""
        super().resizeEvent(event)
        self._fit_items()

    def showEvent(self, event):
        """Fetch what arrived while another page was open."""
        super().showEvent(event)
        self.refresh_notifications()

    def _on_new_notification(self):
        """Show a notification that just arrived, when the page is visible."""
        if self.isVisible():
            self.refresh_notifications()

    def on_notification_selection_changed(self):
        """Track the selected notification for mouse and keyboard navigation."""
        selected_items = self.notifications_list.selectedItems()
        self.selected_notification = (
            selected_items[0].data(Qt.ItemDataRole.UserRole) if selected_items else None
        )
        self.update_button_states()

    def update_button_states(self):
        """Update button enabled states based on selection."""
        self.mark_read_button.setEnabled(self.selected_notification is not None)
        self.delete_button.setEnabled(self.selected_notification is not None)

    def mark_selected_as_read(self):
        """Mark the selected notification as read."""
        if self.selected_notification is None:
            return

        if self.notification_manager.mark_as_read(self.selected_notification):
            log_info("Notification marked as read")
            self.refresh_notifications()
        else:
            log_error("Failed to mark notification as read")

    def mark_all_as_read(self):
        """Mark all notifications as read."""
        if self.notification_manager.mark_all_as_read():
            log_info("All notifications marked as read")
            self.refresh_notifications()
        else:
            log_error("Failed to mark all notifications as read")

    def delete_selected(self):
        """Delete the selected notification."""
        if self.selected_notification is None:
            return

        reply = QMessageBox.question(
            self,
            "Delete Notification",
            "Delete this notification?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )

        if reply == QMessageBox.StandardButton.Yes:
            if self.notification_manager.delete_notification(self.selected_notification):
                log_info("Notification deleted")
                self.refresh_notifications()
            else:
                log_error("Failed to delete notification")

    def clear_all_notifications(self):
        """Clear all notifications with confirmation."""
        reply = QMessageBox.question(
            self,
            "Clear All Notifications",
            "Clear all notifications? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )

        if reply == QMessageBox.StandardButton.Yes:
            if self.notification_manager.clear_all():
                log_info("All notifications cleared")
                self.refresh_notifications()
            else:
                log_error("Failed to clear notifications")
