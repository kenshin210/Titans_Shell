from PyQt6.QtCore import QObject, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QDialog

from Application.core import cast_autosetup, kde_connect, modules, titans_cast
from Application.ui.Settings.DebugLogging import log_info, log_warning
from Application.ui.dialogs.themed_message_box import ThemedMessageBox


class Integrations(QObject):
    """Titans Cast on the Home screen and the pairing requests of KDE Connect."""

    def __init__(self, shell):
        """Prepare for the given shell window; both parts are optional modules."""
        super().__init__(shell)
        self.shell = shell

    def setup_titans_cast(self, startup=False):
        """Start or stop the Titans Cast integration to match its module switch."""
        receiver = getattr(self.shell, "_titans_cast_receiver", None)
        if not modules.is_active(self.shell.config, "titans_cast"):
            autosetup = getattr(self.shell, "_titans_cast_autosetup", None)
            if autosetup is not None:
                autosetup.stop()
            if receiver is not None:
                receiver.shutdown()
                receiver.changed.disconnect(self.update_cast_label)
                receiver.deleteLater()
                self.shell._titans_cast_receiver = None
            self.update_cast_label()
            return
        if receiver is None:
            receiver = titans_cast.receiver_for(self.shell)
            receiver.changed.connect(self.update_cast_label)
            if startup and self.shell.config.get("_titans_cast_autostart", True):
                QTimer.singleShot(0, receiver.start)
            if getattr(self.shell, "_titans_cast_autosetup", None) is None:
                autosetup = cast_autosetup.setup_for(self.shell)
                autosetup.installer.changed.connect(self.update_cast_label)
            self.shell._titans_cast_autosetup.begin()
        self.update_cast_label()

    def update_cast_label(self):
        """Show the Titans Cast receiver name and state on the Home screen."""
        if not hasattr(self.shell, "cast_label"):
            return
        receiver = getattr(self.shell, "_titans_cast_receiver", None)
        if receiver is None or not self.shell.config.get("_titans_cast_show_home", True):
            self.shell.cast_label.setVisible(False)
            return
        self.shell.cast_label.setVisible(True)
        text = f"Cast to: {receiver.name()}\n{self._cast_setup_text() or receiver.state_text()}"
        if self.shell.cast_label.text() != text:  # A build reports hundreds of lines a minute.
            self.shell.cast_label.setText(text)

    def _cast_setup_text(self):
        """Short state of a download in progress, or that one waits for the user; '' otherwise."""
        installer = getattr(self.shell, "_titans_cast_installer", None)
        if installer is not None and installer.running:
            return "Setting up (" + installer.step.partition(":")[0].lower() + ")"
        autosetup = getattr(self.shell, "_titans_cast_autosetup", None)
        return "Setup needed: open this page" if autosetup is not None and autosetup.problem else ""

    def setup_kde_connect(self):
        """Start or stop listening for KDE Connect devices to match the module switch."""
        watcher = getattr(self.shell, "kde_connect_watcher", None)
        if not modules.is_active(self.shell.config, "kde_connect"):
            if watcher is not None:
                watcher.stop()
                watcher.deleteLater()
                self.shell.kde_connect_watcher = None
            self.show_kde_connect_requests([])
            return
        if watcher is None:
            watcher = kde_connect.KdeConnectWatcher(self.shell)
            watcher.requests.connect(self.show_kde_connect_requests)
            self.shell.kde_connect_watcher = watcher
        watcher.start()

    def show_kde_connect_requests(self, devices):
        """Ask about the first new pairing request; close a prompt whose request is gone."""
        self._kde_connect_requests = devices
        asking = {(device.id, device.key) for device in devices}
        self._kde_connect_answered = getattr(self, "_kde_connect_answered", set()) & asking
        dialog = getattr(self, "_kde_connect_dialog", None)
        if dialog is not None:
            if dialog.property("request") not in {f"{device_id} {key}" for device_id, key in asking}:
                dialog.done(QDialog.DialogCode.Rejected)
            return
        if self.shell.shell_sleeping:
            return  # The desktop shows its own notification; wake-up checks again.
        waiting = [device for device in devices if (device.id, device.key) not in self._kde_connect_answered]
        if not waiting:
            return
        if QApplication.activeModalWidget() is not None:
            if not getattr(self, "_kde_connect_retrying", False):
                self._kde_connect_retrying = True
                QTimer.singleShot(1000, self._retry_kde_connect_prompt)
            return
        device = waiting[0]
        dialog = ThemedMessageBox(
            self.shell, title="KDE Connect",
            message=f"{device.name} wants to pair with this PC.\n\nKey: {device.key}\n"
                    "Only accept if the same key is shown on that device.",
            theme_color=self.shell.get_theme_color(),
        )
        dialog.message_label.setTextFormat(Qt.TextFormat.PlainText)
        dialog.yes_btn.setText("Pair")
        dialog.no_btn.setText("Reject")
        dialog.setProperty("request", f"{device.id} {device.key}")
        self._kde_connect_dialog = dialog
        dialog.finished.connect(lambda result: self.answer_kde_connect_request(device, result))
        dialog.open()
        dialog.no_btn.setFocus()

    def _retry_kde_connect_prompt(self):
        """Try the pairing prompt again after another dialog was in the way."""
        self._kde_connect_retrying = False
        self.show_kde_connect_requests(self._kde_connect_requests)

    def answer_kde_connect_request(self, device, result):
        """Send the user's answer to a pairing request, unless the request already ended."""
        dialog, self._kde_connect_dialog = self._kde_connect_dialog, None
        dialog.deleteLater()
        if not any((item.id, item.key) == (device.id, device.key) for item in self._kde_connect_requests):
            return
        self._kde_connect_answered.add((device.id, device.key))
        accepted = result == QDialog.DialogCode.Accepted
        answer = kde_connect.accept if accepted else kde_connect.reject

        def finished(outcome):
            """Report a failed answer, then look for further requests."""
            if isinstance(outcome, Exception):
                log_warning(f"KDE Connect pairing with {device.name} failed: {outcome}")
                if accepted:
                    self.shell.show_error_overlay("KDE Connect", f"Could not pair: {outcome}")
            else:
                log_info(f"KDE Connect pairing with {device.name} {'accepted' if accepted else 'rejected'}.")
            watcher = getattr(self.shell, "kde_connect_watcher", None)
            if watcher is not None:
                watcher.check()

        self.shell.run_async(lambda: answer(device.id), finished)
