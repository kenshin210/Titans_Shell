"""Keep the notifications KDE shows in the Titans notification history.

Every desktop notification is a ``Notify`` call on the session bus. This
listens to those calls with ``busctl monitor`` (part of systemd), so the inbox
gets what KDE gets, Titans' own messages included, and KDE keeps showing them.
Only notifications sent while Titans runs can be collected.
"""

import json
import re
import shutil
from html import unescape

from PyQt6.QtCore import QObject, QProcess, QTimer, pyqtSignal

from Application.core import modules
from Application.ui.Settings.DebugLogging import log_info, log_warning

SERVICE = "org.freedesktop.Notifications"
MATCHES = (
    f"type='method_call',interface='{SERVICE}',member='Notify'",
    f"type='method_return',sender='{SERVICE}'",
)
NOTIFY_SIGNATURE = "susssasa{sv}i"
RESTART_DELAY_MS = 5_000
MAX_RESTARTS = 5
MAX_TEXT = 2_000
# Pictures are part of the message; anything larger than this is not a notification.
MAX_LINE_BYTES = 64 * 1024 * 1024
_BREAK_RE = re.compile(r"<\s*(br|/p)\s*/?\s*>", re.IGNORECASE)
_TAG_RE = re.compile(r"</?[a-zA-Z][^<>]*>")


def plain_text(text):
    """Turn the small HTML subset allowed in a notification into plain text."""
    return unescape(_TAG_RE.sub("", _BREAK_RE.sub("\n", text))).strip()[:MAX_TEXT]


def parse_notify(message):
    """Return the notification in a decoded Notify call, or None when there is nothing to keep."""
    payload = message.get("payload") or {}
    if payload.get("type") != NOTIFY_SIGNATURE:
        return None
    app_name, replaces, _icon, title, body, _actions, hints, _timeout = payload["data"]

    def hint(name):
        """Return the value of a hint, or None."""
        entry = hints.get(name)
        return entry.get("data") if isinstance(entry, dict) else None

    if hint("transient"):
        return None  # The sender asked for it not to be kept; KDE does the same.
    title, body = plain_text(title), plain_text(body)
    if not title and not body:
        return None
    return {
        "title": title or app_name,
        "body": body,
        "category": str(hint("category") or "general"),
        "app_name": plain_text(str(app_name)) or "Unknown application",
        "replaces": int(replaces),
    }


class NotificationMonitor(QObject):
    """Store each desktop notification in the history; ``changed`` follows every change."""

    changed = pyqtSignal()

    def __init__(self, history, parent=None):
        """Remember where to store notifications; nothing runs until ``start``."""
        super().__init__(parent)
        self.history = history
        self.process = None
        self._buffer = b""
        self._waiting = {}  # (sender, cookie) of a Notify call -> history id
        self._shown = {}  # id given by the desktop -> history id
        self._restarts = 0
        self._restart_timer = QTimer(self)
        self._restart_timer.setSingleShot(True)
        self._restart_timer.timeout.connect(self._launch)

    @property
    def running(self):
        """True while desktop notifications are being collected."""
        return self.process is not None

    def start(self):
        """Begin collecting; does nothing when already running."""
        self._restarts = 0
        if self.process is None:
            self._launch()

    def stop(self):
        """Stop collecting."""
        self._restart_timer.stop()
        process, self.process = self.process, None
        if process is not None:
            process.blockSignals(True)
            process.terminate()
            if not process.waitForFinished(1000):
                process.kill()
                process.waitForFinished(1000)
            process.deleteLater()

    def _launch(self):
        """Start the bus listener."""
        busctl = shutil.which("busctl")
        if busctl is None:
            log_warning("Desktop notifications are not collected: busctl is not installed.")
            return
        self._buffer = b""
        self._waiting.clear()
        process = QProcess(self)
        self.process = process
        process.setStandardErrorFile(QProcess.nullDevice())
        process.readyReadStandardOutput.connect(self._read)
        process.finished.connect(self._ended)
        process.errorOccurred.connect(
            lambda error: self._ended() if error == QProcess.ProcessError.FailedToStart else None
        )
        process.start(
            busctl,
            ["--user", "--json=short", *(f"--match={match}" for match in MATCHES), "monitor"],
        )

    def _ended(self, *_args):
        """Try again a few times after the listener stopped by itself."""
        process, self.process = self.process, None
        if process is None:
            return
        process.deleteLater()
        if self._restarts >= MAX_RESTARTS:
            log_warning("Desktop notifications are no longer collected: the listener keeps stopping.")
            return
        self._restarts += 1
        self._restart_timer.start(RESTART_DELAY_MS)

    def _read(self):
        """Handle every complete message the listener printed."""
        if self.process is None:
            return
        self._buffer += bytes(self.process.readAllStandardOutput())
        *lines, self._buffer = self._buffer.split(b"\n")
        if len(self._buffer) > MAX_LINE_BYTES:
            self._buffer = b""
        for line in lines:
            try:
                self._handle(json.loads(line))
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                log_warning(f"Skipped a desktop notification that could not be read: {error}")
            except Exception as error:  # the history database cannot be written
                log_warning(f"Could not keep a desktop notification: {error}")

    def _handle(self, message):
        """Store a Notify call, or link its reply to the stored entry."""
        if message.get("type") == "method_return":
            key = (message.get("destination"), message.get("reply_cookie"))
            history_id = self._waiting.pop(key, None)
            payload = message.get("payload") or {}
            if history_id is not None and payload.get("type") == "u":
                self._shown[payload["data"][0]] = history_id
                while len(self._shown) > self.history.MAX_NOTIFICATIONS:
                    del self._shown[next(iter(self._shown))]
            return
        entry = parse_notify(message)
        if entry is None:
            return
        self._restarts = 0
        # Progress messages replace their earlier text; keep them as one entry.
        history_id = self._shown.get(entry.pop("replaces"))
        if history_id is None or not self.history.update_notification(history_id, entry["title"], entry["body"]):
            history_id = self.history.add_notification(**entry)
        self._waiting[(message.get("sender"), message.get("cookie"))] = history_id
        while len(self._waiting) > 50:
            del self._waiting[next(iter(self._waiting))]
        self.changed.emit()


def setup_notification_monitor(shell):
    """Start or stop collecting, following the module switch."""
    monitor = getattr(shell, "notification_monitor", None)
    if not modules.is_active(shell.config, "notifications"):
        if monitor is not None:
            monitor.stop()
        return
    if monitor is None:
        from Application.core.notification_history import NotificationHistoryManager

        try:
            monitor = NotificationMonitor(NotificationHistoryManager(), shell)
        except Exception as error:
            log_warning(f"The notification history cannot be used: {error}")
            return
        shell.notification_monitor = monitor
    monitor.start()
    log_info("Collecting desktop notifications for the Notification Inbox.")
