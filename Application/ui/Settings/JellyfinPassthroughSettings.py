"""Settings page for Jellyfin Desktop HDMI audio passthrough."""

from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from Application.core import jellyfin_passthrough
from Application.styles import load_stylesheet
from Application.ui.dialogs.themed_message_box import ThemedMessageBox

RUNNING_TEXT = {
    "check": "Checking the hardware and current settings...",
    "preview": "Working out the changes. Nothing is changed yet...",
    "apply": "Applying the changes...",
    "undo_preview": "Reading the last backup. Nothing is changed yet...",
    "undo": "Restoring the previous settings...",
}
FINISHED_TEXT = {
    "check": "Check complete. No problems found.",
    "preview": "This is what would change. Nothing was changed.",
    "apply": "Finished. Read the result below, then play a film and check the format on the receiver's display.",
    "undo_preview": "This is what would be restored. Nothing was changed.",
    "undo": "Finished. Read the result below.",
}


class JellyfinPassthroughSettingsWidget(QWidget):
    def __init__(self, shell):
        """Build the page: explanation, actions, direct ALSA option and the report."""
        super().__init__()
        self.shell = shell
        self.tool = jellyfin_passthrough.passthrough_for(shell)
        self._ask_after = None
        self.setObjectName("soundDisplaySettings")
        self.setStyleSheet(load_stylesheet(theme_color=shell.get_theme_color()))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(35, 35, 35, 35)
        layout.setSpacing(14)
        title = QLabel("Jellyfin Audio")
        title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold;")
        layout.addWidget(title)
        description = QLabel(
            "Sends Dolby and DTS sound from Jellyfin Desktop to your AV receiver untouched over HDMI. "
            "For PCs with an NVIDIA graphics card. Connect and turn on the receiver, and close Jellyfin first. "
            "Settings are backed up before any change, and PipeWire stays in place."
        )
        description.setWordWrap(True)
        description.setStyleSheet("color: #BBBBBB; font-size: 15px;")
        layout.addWidget(description)

        row = QHBoxLayout()
        self.check_button = QPushButton("Check Setup")
        self.preview_button = QPushButton("Preview Changes")
        self.apply_button = QPushButton("Apply Fix")
        self.undo_button = QPushButton("Undo Last Fix")
        self.check_button.clicked.connect(lambda: self.run("check"))
        self.preview_button.clicked.connect(lambda: self.run("preview"))
        self.apply_button.clicked.connect(lambda: self.run("preview", ask_after="apply"))
        self.undo_button.clicked.connect(lambda: self.run("undo_preview", ask_after="undo"))
        for button in (self.check_button, self.preview_button, self.apply_button, self.undo_button):
            button.setObjectName("soundDisplayButton")
            row.addWidget(button)
        layout.addLayout(row)

        self.alsa_direct = QCheckBox("Bypass PipeWire for Jellyfin (only if TrueHD or DTS-HD does not work)")
        self.alsa_direct.setStyleSheet(
            "QCheckBox { color: #FFFFFF; font-size: 15px; spacing: 10px; }"
            "QCheckBox::indicator { width: 18px; height: 18px; border: 2px solid #999999;"
            " border-radius: 4px; background-color: #222222; }"
            f"QCheckBox::indicator:checked {{ background-color: {shell.get_theme_color()}; border-color: #FFFFFF; }}"
        )
        layout.addWidget(self.alsa_direct)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #DDDDDD; font-size: 15px;")
        layout.addWidget(self.status)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setPlaceholderText("The report appears here.")
        self.report.setStyleSheet(
            "QPlainTextEdit { background-color: rgba(20, 20, 20, 220); color: #DDDDDD; font-family: monospace;"
            " font-size: 13px; border: 1px solid rgba(255, 255, 255, 30); border-radius: 8px; padding: 8px; }"
        )
        layout.addWidget(self.report, stretch=1)

        self.status.setText(
            "Start with Check Setup. It changes nothing." if jellyfin_passthrough.SCRIPT.is_file()
            else "JellyfinPassthrough.sh is missing from the Titans folder. Reinstall or update Titans."
        )
        self.tool.changed.connect(self.sync)
        self.tool.finished.connect(self.on_finished)
        self.sync()

    def run(self, action, ask_after=None):
        """Start an action; ``ask_after`` is the changing action to offer once the preview succeeds."""
        if self.tool.process is None:
            self._ask_after = ask_after
            self.tool.start(action, self.alsa_direct.isChecked())

    def sync(self):
        """Show the current output and enable what can be used now."""
        running = self.tool.process is not None
        ready = not running and jellyfin_passthrough.SCRIPT.is_file()
        for button in (self.check_button, self.preview_button, self.apply_button, self.alsa_direct):
            button.setEnabled(ready)
        self.undo_button.setEnabled(ready and jellyfin_passthrough.has_backup())
        if running:
            self.status.setText(RUNNING_TEXT[self.tool.action])
        if self.report.toPlainText() != self.tool.output:
            self.report.setPlainText(self.tool.output)
            bar = self.report.verticalScrollBar()
            bar.setValue(bar.maximum())

    def on_finished(self, action, success):
        """Show the result, and ask before continuing from a preview to the real change."""
        following, self._ask_after = self._ask_after, None
        if not success:
            suffix = " Nothing was changed." if action not in jellyfin_passthrough.CHANGING_ACTIONS else ""
            self.status.setText(f"A problem was found. See the ERROR lines below.{suffix}")
            return
        self.status.setText(FINISHED_TEXT[action])
        if following is None or not self.isVisible():
            return
        if following == "apply":
            title, message = "Apply Jellyfin Fix", (
                "Apply the changes listed in the report? This updates Jellyfin's audio settings, adds one "
                "WirePlumber rule and restarts WirePlumber, so sound stops for a moment. "
                "Your current settings are backed up first."
            )
        else:
            title, message = "Undo Jellyfin Fix", (
                "Restore the files listed in the report? WirePlumber restarts, so sound stops for a moment."
            )
        dialog = ThemedMessageBox(
            self.shell, title=title, message=message, theme_color=self.shell.get_theme_color())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.run(following)
        else:
            self.status.setText("Cancelled. Nothing was changed.")
