"""Settings page for arranging application tiles and managing home profiles."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QCheckBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from Application.core.home_profiles import CAROUSEL, GRID, LAYOUTS, home_layout, normalize_home_profiles
from Application.ui.Settings.DebugLogging import log_info


class HomeProfilesWidget(QWidget):
    """Configure named home layouts with reorderable, hideable app tiles."""

    def __init__(self, shell):
        """Build the Home Screen Profiles settings page: profile selection,
        page-split options, a drag-and-drop application list with hide
        checkboxes, and profile management buttons."""
        super().__init__()
        self.shell = shell
        self.profiles = normalize_home_profiles(shell.config)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)

        title = QLabel("Home Screen Profiles")
        title.setStyleSheet("font-size: 24px; font-weight: bold;")
        layout.addWidget(title)
        description = QLabel(
            "Choose a profile, drag applications to reorder them, and uncheck "
            "applications to hide them from the Home screen."
        )
        description.setWordWrap(True)
        layout.addWidget(description)

        profile_row = QHBoxLayout()
        profile_row.addWidget(QLabel("Active profile:"))
        self.profile_combo = QComboBox()
        self.profile_combo.addItems(self.profiles)
        self.profile_combo.setCurrentText(
            shell.config.get("_active_home_profile", "Default")
        )
        profile_row.addWidget(self.profile_combo, stretch=1)
        layout.addLayout(profile_row)

        layout_row = QHBoxLayout()
        layout_row.addWidget(QLabel("Layout:"))
        self.layout_combo = QComboBox()
        self.layout_combo.addItems(LAYOUTS)
        self.layout_combo.setCurrentText(home_layout(shell.config))
        layout_row.addWidget(self.layout_combo)
        self.layout_hint = QLabel()
        self.layout_hint.setWordWrap(True)
        layout_row.addWidget(self.layout_hint, stretch=1)
        layout.addLayout(layout_row)
        self.layout_combo.currentTextChanged.connect(self._save_page_settings)

        page_row = QHBoxLayout()
        self.pages_enabled = QCheckBox("Split Home into pages")
        self.pages_enabled.setChecked(shell.config.get("_home_pages_enabled", True))
        page_row.addWidget(self.pages_enabled)
        page_row.addWidget(QLabel("Apps per page:"))
        self.page_size = QSpinBox()
        self.page_size.setRange(1, 30)
        size = shell.config.get("_home_page_size", 6)
        self.page_size.setValue(size if isinstance(size, int) and not isinstance(size, bool) else 6)
        page_row.addWidget(self.page_size)
        self.page_animation = QCheckBox("Animate page transitions")
        self.page_animation.setChecked(shell.config.get("_home_page_animation", True))
        page_row.addWidget(self.page_animation)
        page_row.addWidget(QLabel("Duration (ms):"))
        self.page_duration = QSpinBox()
        self.page_duration.setRange(100, 1000)
        self.page_duration.setSingleStep(50)
        duration = shell.config.get("_home_page_animation_ms", 220)
        self.page_duration.setValue(duration if isinstance(duration, int) and not isinstance(duration, bool) else 220)
        page_row.addWidget(self.page_duration)
        layout.addLayout(page_row)
        hint = QLabel("Move left or right past the last app to change pages. Bumpers switch tabs.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.pages_enabled.toggled.connect(self._save_page_settings)
        self.page_size.valueChanged.connect(self._save_page_settings)
        self.page_animation.toggled.connect(self._save_page_settings)
        self.page_duration.valueChanged.connect(self._save_page_settings)
        self._refresh_page_controls()

        self.application_list = QListWidget()
        self.application_list.setDragDropMode(
            QListWidget.DragDropMode.InternalMove
        )
        self.application_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.application_list.setStyleSheet(
            "QListWidget { background: rgba(25,25,25,220); color: white; "
            "border: 1px solid rgba(255,255,255,50); padding: 6px; }"
        )
        layout.addWidget(self.application_list, stretch=1)

        buttons = QHBoxLayout()
        self.new_button = QPushButton("New Profile")
        self.save_button = QPushButton("Save Layout")
        self.delete_button = QPushButton("Delete Profile")
        buttons.addWidget(self.new_button)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.delete_button)
        buttons.addStretch()
        layout.addLayout(buttons)
        self.new_button.clicked.connect(self.create_profile)
        self.save_button.clicked.connect(self.save_layout)
        self.delete_button.clicked.connect(self.delete_profile)
        self._load_profile(self.profile_combo.currentText())
        self.profile_combo.currentTextChanged.connect(self._select_profile)

    def _refresh_page_controls(self):
        """Offer only the page settings that the chosen layout uses, and describe the layout."""
        layout = self.layout_combo.currentText()
        paged = layout != CAROUSEL and self.pages_enabled.isChecked()
        self.pages_enabled.setEnabled(layout != CAROUSEL)
        self.page_size.setEnabled(paged)
        flips = paged or layout == GRID  # A full grid always goes on on another page.
        self.page_animation.setEnabled(flips)
        self.page_duration.setEnabled(flips and self.page_animation.isChecked())
        self.layout_hint.setText({
            "Row": "All apps of a page side by side.",
            "Grid": "Several rows. A page never has more apps than fit on the screen.",
            "Carousel": "The selected app large in the middle, all others beside it. It has no pages.",
        }[layout])

    def _save_page_settings(self):
        """Persist the layout, page-split and animation settings to the shell config,
        update dependent control enablement, and refresh the Home view."""
        self.shell.config["_home_layout"] = self.layout_combo.currentText()
        self.shell.config["_home_pages_enabled"] = self.pages_enabled.isChecked()
        self.shell.config["_home_page_size"] = self.page_size.value()
        self.shell.config["_home_page_animation"] = self.page_animation.isChecked()
        self.shell.config["_home_page_animation_ms"] = self.page_duration.value()
        self._refresh_page_controls()
        self.shell.save_config_file()
        self.shell.refresh_applications_view()

    def _select_profile(self, name):
        """Activate the chosen profile on the shell and load it into the editor."""
        if name in self.profiles:
            self.shell.apply_home_profile(name)
            self._load_profile(name)

    def _load_profile(self, name):
        """Populate the application list from a profile's ordering, checking
        visible apps and unchecking hidden ones."""
        if not name or name not in self.profiles:
            return
        self.application_list.clear()
        profile = self.profiles[name]
        hidden = set(profile["hidden"])
        for app_name in profile["order"]:
            item = QListWidgetItem(app_name)
            item.setFlags(
                item.flags()
                | Qt.ItemFlag.ItemIsDragEnabled
                | Qt.ItemFlag.ItemIsDropEnabled
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            item.setCheckState(
                Qt.CheckState.Unchecked if app_name in hidden else Qt.CheckState.Checked
            )
            self.application_list.addItem(item)
        self.delete_button.setEnabled(len(self.profiles) > 1)

    def _read_layout(self):
        """Return the (order, hidden) lists reflecting the current list widget state."""
        order = []
        hidden = []
        for index in range(self.application_list.count()):
            item = self.application_list.item(index)
            order.append(item.text())
            if item.checkState() == Qt.CheckState.Unchecked:
                hidden.append(item.text())
        return order, hidden

    def save_layout(self):
        """Store the edited layout under the current profile, persist the shell
        config, and refresh the Home screen."""
        name = self.profile_combo.currentText()
        if not name:
            return
        order, hidden = self._read_layout()
        self.profiles[name] = {"order": order, "hidden": hidden}
        self.shell.config["_home_profiles"] = self.profiles
        self.shell.config["_active_home_profile"] = name
        self.shell.save_config_file()
        self.shell.refresh_applications_view()
        log_info(f"Saved home-screen layout profile: {name}")

    def create_profile(self):
        """Prompt for a new profile name, seed it from the current layout, and
        save it; rejects empty or duplicate names."""
        name, accepted = QInputDialog.getText(self, "New Home Profile", "Profile name:")
        name = name.strip()
        if not accepted:
            return
        if not name:
            QMessageBox.warning(self, "Invalid Profile", "Profile name cannot be empty.")
            return
        if name in self.profiles:
            QMessageBox.warning(self, "Profile Exists", "Choose a different profile name.")
            return
        order, hidden = self._read_layout()
        self.profiles[name] = {"order": order, "hidden": hidden}
        self.profile_combo.addItem(name)
        self.profile_combo.setCurrentText(name)
        self.save_layout()

    def delete_profile(self):
        """Delete the selected profile after confirmation, switching to a
        fallback profile; the last remaining profile cannot be deleted."""
        name = self.profile_combo.currentText()
        if len(self.profiles) <= 1 or name not in self.profiles:
            return
        answer = QMessageBox.question(
            self,
            "Delete Home Profile",
            f"Delete the '{name}' home-screen profile?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        del self.profiles[name]
        self.shell.config["_home_profiles"] = self.profiles
        self.profile_combo.blockSignals(True)
        self.profile_combo.removeItem(self.profile_combo.findText(name))
        fallback = self.profile_combo.itemText(0)
        self.profile_combo.setCurrentText(fallback)
        self.profile_combo.blockSignals(False)
        self.shell.config["_active_home_profile"] = fallback
        self.shell.save_config_file()
        self._load_profile(fallback)
        self.shell.refresh_applications_view()
        log_info(f"Deleted home-screen layout profile: {name}")

