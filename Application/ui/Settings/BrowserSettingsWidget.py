from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout, QWidget

from Application.core import admin_helper
from Application.styles import load_stylesheet
from Application.ui.dialogs.themed_message_box import ThemedMessageBox
from Application.ui.Settings.AsyncTask import TaskRunnerMixin
from Application.ui.Settings.DebugLogging import log_info, log_warning


class BrowserSettingsWidget(QWidget, TaskRunnerMixin):
    def __init__(self, shell):
        """Build the Firefox settings page with an uBlock Origin install button
        and a status label.
        """
        super().__init__()
        self.shell = shell
        self.setObjectName("soundDisplaySettings")
        self.setStyleSheet(load_stylesheet(theme_color=shell.get_theme_color()))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(35, 35, 35, 35)
        layout.setSpacing(18)
        title = QLabel("Firefox Browser")
        title.setObjectName("soundDisplayTitle")
        layout.addWidget(title)

        description = QLabel(
            "Install uBlock Origin for Arch Linux's Firefox package. It applies to Firefox "
            "outside Titans too. Restart Firefox and approve or enable the add-on if prompted."
        )
        description.setObjectName("soundDisplayDescription")
        description.setWordWrap(True)
        layout.addWidget(description)

        self.install_button = QPushButton("Install uBlock Origin")
        self.install_button.setObjectName("soundDisplayButton")
        self.install_button.clicked.connect(self.install)
        layout.addWidget(self.install_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.status = QLabel()
        self.status.setObjectName("soundDisplayStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch()

    def showEvent(self, event):
        """Reapply the stylesheet with the current theme color when shown."""
        self.setStyleSheet(load_stylesheet(theme_color=self.shell.get_theme_color()))
        super().showEvent(event)

    def install(self):
        """After confirmation, install the Arch firefox-ublock-origin package in
        the background and report progress in the status label.
        """
        dialog = ThemedMessageBox(
            self.window(), title="Install uBlock Origin",
            message=(
                "Install the Arch Firefox uBlock Origin package for all users? "
                "This requires administrator access and also affects Firefox outside Titans."
            ),
            theme_color=self.shell.get_theme_color(),
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        self.install_button.setEnabled(False)
        self.status.setText("Installing uBlock Origin... this can take a few minutes.")

        def work():
            """Install the package off the UI thread."""
            return admin_helper.run("install-package", ["firefox-ublock-origin"])

        def done(result):
            """Report the installation outcome and re-enable the install button."""
            self.install_button.setEnabled(True)
            if isinstance(result, Exception):
                log_warning("Browser settings: uBlock Origin installation failed.", details=str(result))
                self.status.setText(f"Could not install uBlock Origin: {result}")
                return
            log_info("Browser settings: installed Firefox uBlock Origin package.")
            self.status.setText(
                "Package installed. Restart Firefox and approve or enable uBlock Origin if prompted."
            )

        self.run_async(work, done)
