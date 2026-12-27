"""Settings page to export the look of Titans as one file and to import such files."""

from pathlib import Path

from PyQt6.QtCore import QStandardPaths, Qt, QTimer
from PyQt6.QtWidgets import (
    QCheckBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from Application.core import corner_style, theme_files
from Application.ui.dialogs.file_picker import ControllerFileDialog
from Application.ui.Settings.AsyncTask import TaskRunnerMixin
from Application.ui.Settings.DebugLogging import log_info, log_warning

FILE_FILTER = f"Titans Themes (*{theme_files.EXTENSION});;All Files (*)"


def exports_folder():
    """Where exported themes go: Titans Themes in the Documents folder."""
    documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    return Path(documents or Path.home()) / "Titans Themes"


class ThemeSharingWidget(QScrollArea, TaskRunnerMixin):
    """Export, import and undo the last import."""

    def __init__(self, shell):
        """Build the page."""
        super().__init__()
        self.shell = shell
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("background: transparent; border: none;")

        card = QWidget()
        card.setObjectName("settingsCard")
        card.setStyleSheet(
            "QWidget#settingsCard { background-color: rgba(22, 22, 22, 200); "
            "border: 1px solid rgba(255, 255, 255, 30); border-radius: 14px; }"
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(35, 35, 35, 35)
        layout.setSpacing(18)
        layout.addWidget(self._heading("Share Theme"))
        layout.addWidget(self._text(
            "Save the look of Titans as one file, to keep it or to give it to somebody else: colors, tile style, "
            "background video, navigation sound and the on-screen keyboard. Apps, accounts and other settings are never in it."
        ))

        self.name_input = QLineEdit(theme_files.clean_name(shell.config.get("_theme", "")) or "My Theme")
        self.name_input.setMaxLength(theme_files.MAX_NAME_LENGTH)
        self.name_input.setStyleSheet(
            "background-color: rgba(40, 40, 40, 200); color: white; padding: 10px; font-size: 14px; "
            "border: 1px solid rgba(255, 255, 255, 25); border-radius: 6px;"
        )
        form = QFormLayout()
        form.addRow(QLabel("Theme Name:"), self.name_input)
        layout.addLayout(form)
        self.media_checkbox = QCheckBox("Include the background video, sound and picture files")
        self.media_checkbox.setStyleSheet("color: white; font-size: 15px; border: none;")
        self.media_checkbox.setChecked(True)
        layout.addWidget(self.media_checkbox)
        layout.addWidget(self._text("Share only videos, sounds and pictures you are allowed to pass on."))

        self.export_button = self._button("Export Theme", self.export, accent=True)
        self.import_button = self._button("Import Theme...", self.choose_file)
        self.undo_button = self._button("Undo Last Import", self.undo)
        self.undo_button.setEnabled(bool(shell.config.get(theme_files.BEFORE_IMPORT)))
        buttons = QHBoxLayout()
        for button in (self.export_button, self.import_button, self.undo_button):
            buttons.addWidget(button)
        buttons.addStretch()
        layout.addLayout(buttons)

        self.status = self._text("")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        layout.addStretch()
        self.setWidget(card)

    @staticmethod
    def _heading(text):
        """The title of the page."""
        label = QLabel(text)
        label.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold; border: none;")
        return label

    @staticmethod
    def _text(text):
        """A paragraph of the page."""
        label = QLabel(text)
        label.setWordWrap(True)
        label.setStyleSheet("color: #AAAAAA; font-size: 14px; border: none;")
        return label

    def _button(self, text, action, accent=False):
        """A button of the page."""
        color = self.shell.get_theme_color() if accent else "rgba(40, 40, 40, 200)"
        button = QPushButton(text)
        button.setStyleSheet(
            f"QPushButton {{ background-color: {color}; color: white; padding: 12px 24px; font-weight: bold; "
            "border-radius: 8px; font-size: 15px; } QPushButton:disabled { color: #666666; }"
        )
        button.clicked.connect(lambda _checked: action())
        return button

    def _busy(self, text=None):
        """Show what is going on and block the buttons; without a text it is over."""
        for button in (self.export_button, self.import_button):
            button.setEnabled(text is None)
        self.undo_button.setEnabled(text is None and bool(self.shell.config.get(theme_files.BEFORE_IMPORT)))
        if text is not None:
            self.status.setText(text)

    def export(self):
        """Write the current look into the Titans Themes folder."""
        name = theme_files.clean_name(self.name_input.text())
        if not name:
            self.status.setText("Give the theme a name.")
            return
        target = exports_folder() / (name + theme_files.EXTENSION)
        if target.exists() and QMessageBox.question(
            self, "Export Theme", f"There is already a theme file named '{name}'. Replace it?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        config, media = dict(self.shell.config), self.media_checkbox.isChecked()
        self._busy("Saving the theme...")

        def done(result):
            """Tell where the file is."""
            self._busy()
            if isinstance(result, Exception):
                log_warning("Theme export failed.", details=str(result))
                self.status.setText(str(result))
                return
            log_info(f"Exported theme '{name}'.")
            note = f"\nNot included, because the type or size of the file is not supported: {', '.join(result)}." if result else ""
            self.status.setText(f"Saved as {target}{note}")

        self.run_async(lambda: theme_files.export_theme(config, name, target, media), done)

    def choose_file(self):
        """Pick a theme file, check it and ask before anything changes."""
        folder = exports_folder()
        path, _ = ControllerFileDialog.get_open_file_name(
            self, "Import Theme", str(folder if folder.is_dir() else Path.home()), FILE_FILTER
        )
        if path:
            self.import_file(path)

    def import_file(self, path):
        """Check a theme file, ask, and use it."""
        try:
            theme = theme_files.ThemeFile(path)
        except theme_files.ThemeError as error:
            log_warning("Theme import refused.", details=str(error))
            self.status.setText(str(error))
            return
        parts = ["colors", "tile style", *(theme_files.MEDIA_LABELS[kind] for kind in theme.media)]
        if QMessageBox.question(
            self, "Import Theme",
            f"Use the theme '{theme.name}'? It changes: {', '.join(parts)}. You can undo this afterwards.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self._busy("Importing the theme...")

        def done(result):
            """Use the theme."""
            self._busy()
            if isinstance(result, Exception):
                log_warning("Theme import failed.", details=str(result))
                self.status.setText(str(result))
                return
            log_info(f"Imported theme '{theme.name}'.")
            self.apply(result)

        config = dict(self.shell.config)
        self.run_async(lambda: theme.install(config), done)

    def undo(self):
        """Go back to the look before the last import."""
        previous = self.shell.config.pop(theme_files.BEFORE_IMPORT, None)
        if previous:
            log_info("Went back to the look before the last theme import.")
            self.apply(previous)

    def apply(self, settings):
        """Take over the settings and show them everywhere."""
        shell = self.shell
        shell.config.update(settings)
        shell.save_config_file()
        theme_files.remove_unused(shell.config)
        shell.apply_accessibility_settings()
        corner_style.set_corner_style(shell.config["_corner_style"])
        shell.nav_sound.forget()
        shell.init_video_background()
        shell.refresh_applications_view()
        # The other pages show the old values, and this one the old colour.
        QTimer.singleShot(0, lambda: shell.reopen_settings_section("theme_sharing"))
