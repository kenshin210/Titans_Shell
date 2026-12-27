# -*- coding: utf-8 -*-
from pathlib import Path
import json
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLineEdit,
    QPushButton, QCheckBox, QMessageBox, QStackedWidget,
    QListWidget, QComboBox, QCompleter, QLabel, QScrollArea, QTabWidget,
    QApplication
)
from PyQt6.QtCore import Qt

from Application.core.config import DEFAULT_VIDEO_PATH
from Application.core import corner_style
from Application.core.theme_files import theme_names
from Application.ui.Settings.controller_focus import SettingsFocusOverlay
from Application.ui.Settings.DebugLogging import log_error, log_info, log_warning
from Application.ui.Settings.ModulesSettings import module_page
from Application.ui.Settings.sidebar import SidebarNav
from Application.ui.Settings.section_tabs import SectionTabsMixin
from Application.ui.Settings.module_recovery import add_settings_tab, build_settings_page, settings_widget
from Application.ui.Settings.tab_style import tab_widget_stylesheet, update_tab_styles

ControllerSettingsWidget = settings_widget("Application.ui.Settings.ControllerSettings", "ControllerSettingsWidget")
OverlaySettingsWidget = settings_widget("Application.ui.Settings.OverlaySettings", "OverlaySettingsWidget")
PerformanceSettingsWidget = settings_widget("Application.ui.Settings.PerformanceSettings", "PerformanceSettingsWidget")
SoundDisplaySettingsWidget = settings_widget("Application.ui.Settings.SoundDisplaySettings", "SoundDisplaySettingsWidget")
NetworkSettingsWidget = settings_widget("Application.ui.Settings.NetworkSettings", "NetworkSettingsWidget")
NavigationSoundCard = settings_widget("Application.ui.Settings.NavigationSoundSettings", "NavigationSoundCard")
BluetoothSettingsWidget = settings_widget("Application.ui.Settings.BluetoothSettings", "BluetoothSettingsWidget")
WeatherSettingsWidget = settings_widget("Application.ui.Settings.WeatherSettings", "WeatherSettingsWidget")
ButtonStyleWidget = settings_widget("Application.ui.Settings.ButtonStyleWidget", "ButtonStyleWidget")
ThemeSharingWidget = settings_widget("Application.ui.Settings.ThemeSharingWidget", "ThemeSharingWidget")
TaskManagerWidget = settings_widget("Application.ui.Settings.TaskManager.TaskManagerWidget", "TaskManagerWidget")
AccessibilitySettingsWidget = settings_widget("Application.ui.Settings.AccessibilitySettingsWidget", "AccessibilitySettingsWidget")
HomeProfilesWidget = settings_widget("Application.ui.Settings.HomeProfilesWidget", "HomeProfilesWidget")
StartupScreenSettingsWidget = settings_widget("Application.ui.Settings.StartupScreenSettings", "StartupScreenSettingsWidget")
BrowserSettingsWidget = settings_widget("Application.ui.Settings.BrowserSettingsWidget", "BrowserSettingsWidget")
ScreensaverSettingsWidget = settings_widget("Application.ui.Settings.ScreensaverSettings", "ScreensaverSettingsWidget")
KdeConnectSettingsWidget = settings_widget("Application.ui.Settings.KdeConnectSettings", "KdeConnectSettingsWidget")
TitansCastSettingsWidget = settings_widget("Application.ui.Settings.TitansCastSettings", "TitansCastSettingsWidget")
AboutDeviceWidget = settings_widget("Application.ui.Settings.About Device.AboutDeviceSettings", "AboutDeviceWidget")

class MenuNavButton(QPushButton):
    def __init__(self, text, parent=None):
        """Create a sidebar navigation button with a pointing-hand cursor."""
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

class BasicSettingsWidget(QWidget, SectionTabsMixin):
    def __init__(
        self, parent_shell, dialog_instance=None, on_toggle_advanced=None,
        initial_section="general"
    ):
        """Build the Basic settings menu for Titans Shell.

        Assembles the sidebar of section buttons, the stacked content pages,
        and the Advanced Menu toggle, then switches to the requested initial
        section (including General sub-tabs such as theme or background).
        """
        super().__init__()
        self.shell = parent_shell
        self.dialog = dialog_instance or parent_shell
        self.on_toggle_advanced = on_toggle_advanced

        theme_color = self.shell.get_theme_color() if hasattr(self.shell, 'get_theme_color') else "#DC143C"

        # Main horizontal layout: Left sidebar + Right content stack
        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(35)

        # ---------------- LEFT SIDEBAR (VIDEO GAME MENU) ----------------
        sidebar_widget = QWidget()
        sidebar_widget.setFixedWidth(280)
        sidebar_widget.setStyleSheet("background: transparent;")
        sidebar_layout = QVBoxLayout(sidebar_widget)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(10)

        menu_header = QLabel("SETTINGS")
        menu_header.setStyleSheet("""
            color: rgba(255, 255, 255, 140);
            font-size: 15px;
            font-weight: bold;
            letter-spacing: 2px;
            padding-left: 6px;
            padding-bottom: 6px;
        """)
        sidebar_layout.addWidget(menu_header)

        self.nav_buttons = []
        self.general_subsections = [
            ("General", "general", self.create_general_page),
            ("Overlays", "overlays", lambda: OverlaySettingsWidget(self.shell)),
            ("Startup", "startup", lambda: StartupScreenSettingsWidget(self.shell)),
            ("Browser", "browser", lambda: BrowserSettingsWidget(self.shell)),
            ("Theme", "theme", self.create_theme_page),
            ("Buttons", "buttons", lambda: ButtonStyleWidget(self.shell)),
            ("Share Theme", "theme_sharing", lambda: ThemeSharingWidget(self.shell)),
            ("Weather", "weather", lambda: module_page(self.shell, "weather", lambda: WeatherSettingsWidget(self.shell))),
            ("Accessibility", "accessibility", lambda: AccessibilitySettingsWidget(self.shell)),
        ]
        # Ordered from most to least important; pages are built from this same list.
        self.sections = [
            ("⚙  General", "general", self.create_general_container),
            ("🎛  Display & Sound", "sound_display", self.create_display_container),
            ("🌐  Network", "network", lambda: NetworkSettingsWidget(self.shell)),
            ("🔵  Bluetooth", "bluetooth", lambda: module_page(self.shell, "bluetooth", lambda: BluetoothSettingsWidget(self.shell))),
            ("📱  KDE Connect", "kde_connect", lambda: module_page(self.shell, "kde_connect", lambda: KdeConnectSettingsWidget(self.shell))),
            ("🎮  Controller", "controller", lambda: module_page(self.shell, "controller", lambda: ControllerSettingsWidget(self.shell))),
            ("🚀  Applications", "applications", self.create_applications_container),
            ("🏠  Home Screen", "home_profiles", lambda: HomeProfilesWidget(self.shell)),
            ("📊  Task Manager", "task_manager", lambda: module_page(self.shell, "task_manager", lambda: TaskManagerWidget(self.shell))),
            ("ℹ  About Device", "about_device", lambda: AboutDeviceWidget(self.shell)),
        ]
        categories = [(label, index) for index, (label, _key, _build) in enumerate(self.sections)]
        self.section_keys = [key for _label, key, _build in self.sections]

        nav = SidebarNav()
        for label, idx in categories:
            btn = MenuNavButton(label.replace("&", "&&"))
            btn.clicked.connect(lambda checked, i=idx: self.switch_tab(i))
            nav.add_button(btn)
            self.nav_buttons.append(btn)
        sidebar_layout.addWidget(nav, stretch=1)

        # Sidebar Toggle Button (replaces checkbox)
        self.mode_toggle_btn = QPushButton("Advanced Menu")
        self.mode_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_toggle_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: rgba(35, 35, 35, 170);
                color: #FFFFFF;
                font-size: 15px;
                font-weight: bold;
                padding: 14px 20px;
                border-radius: 10px;
                border: 2px solid rgba(255, 255, 255, 30);
                text-align: center;
            }}
            QPushButton:hover, QPushButton:focus {{
                color: #FFFFFF;
                background-color: rgba(65, 65, 65, 220);
                border: 2px solid {theme_color};
            }}
        """)
        self.mode_toggle_btn.clicked.connect(self.handle_mode_toggle)
        sidebar_layout.addWidget(self.mode_toggle_btn)

        # Bottom Left: Back to Shell button
        self.back_btn = QPushButton("← Back to Shell")
        self.back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: rgba(35, 35, 35, 170);
                color: #FFFFFF;
                font-size: 15px;
                font-weight: bold;
                padding: 14px 20px;
                border-radius: 10px;
                border: 2px solid rgba(255, 255, 255, 30);
                text-align: center;
            }}
            QPushButton:hover, QPushButton:focus {{
                color: #FFFFFF;
                background-color: rgba(65, 65, 65, 220);
                border: 2px solid {theme_color};
            }}
        """)
        self.back_btn.clicked.connect(self.shell.show_home_page)
        sidebar_layout.addWidget(self.back_btn)

        root_layout.addWidget(sidebar_widget)

        # ---------------- RIGHT CONTENT AREA (STACKED PAGES) ----------------
        self.pages = QStackedWidget()
        self.pages.setStyleSheet("background: transparent;")

        self.init_section_tabs()
        for _label, _key, build_page in self.sections:
            self.pages.addWidget(build_settings_page(build_page, _key))

        root_layout.addWidget(self.pages, stretch=1)
        self.controller_focus_overlay = SettingsFocusOverlay(self)

        self.open_named_section(initial_section)

    def handle_mode_toggle(self):
        """Ask the host dialog to switch from the Basic to the Advanced menu."""
        if self.on_toggle_advanced:
            # Currently in Basic, switch to Advanced (True)
            self.on_toggle_advanced(True)

    def switch_tab(self, index):
        """Show the page at the given index and restyle the sidebar buttons.

        Updates current_section (resolving named tabs) and highlights
        the active navigation button with the theme accent color.
        """
        self.pages.setCurrentIndex(index)
        self.sync_current_section()
        theme_color = self.shell.get_theme_color() if hasattr(self.shell, 'get_theme_color') else "#DC143C"
        for i, btn in enumerate(self.nav_buttons):
            if i == index:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background-color: rgba(65, 65, 65, 220);
                        color: #FFFFFF;
                        font-size: 16px;
                        font-weight: bold;
                        text-align: left;
                        padding: 13px 20px;
                        border-radius: 10px;
                        border: 1px solid rgba(255, 255, 255, 45);
                        border-left: 6px solid {theme_color};
                    }}
                """)
            else:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: rgba(30, 30, 30, 130);
                        color: #999999;
                        font-size: 16px;
                        font-weight: bold;
                        text-align: left;
                        padding: 13px 20px;
                        border-radius: 10px;
                        border: 1px solid transparent;
                        border-left: 6px solid transparent;
                    }
                    QPushButton:hover, QPushButton:focus {
                        background-color: rgba(45, 45, 45, 180);
                        color: #FFFFFF;
                        border-left: 6px solid rgba(255, 255, 255, 80);
                    }
                """)

    def navigate_tabs(self, direction):
        """Move to the next or previous sidebar section, wrapping around."""
        next_index = (self.pages.currentIndex() + direction) % len(self.nav_buttons)
        self.nav_buttons[next_index].setFocus()
        self.switch_tab(next_index)

    def navigate_embedded_tabs(self, direction):
        """Cycle the tabs of a QTabWidget embedded in the current page.

        Prefers the tab widget containing keyboard focus; returns True when
        a tab change was made and False if the page has no multi-tab widget.
        """
        current_page = self.pages.currentWidget()
        candidates = current_page.findChildren(QTabWidget)
        if isinstance(current_page, QTabWidget):
            candidates.insert(0, current_page)
        tab_widgets = [
            tab_widget for tab_widget in candidates
            if tab_widget.isVisible() and tab_widget.count() > 1
        ]
        if not tab_widgets:
            return False

        focused_widget = QApplication.focusWidget()
        target_tab = None
        while focused_widget is not None and focused_widget is not current_page:
            if isinstance(focused_widget, QTabWidget) and focused_widget in tab_widgets:
                target_tab = focused_widget
                break
            focused_widget = focused_widget.parentWidget()

        if target_tab is None:
            target_tab = tab_widgets[0]
        target_index = (target_tab.currentIndex() + direction) % target_tab.count()
        target_tab.setCurrentIndex(target_index)
        return True

    def create_display_container(self):
        """Build Display & Sound with the Background and Screensaver tabs after its own."""
        page = SoundDisplaySettingsWidget(self.shell)
        keys = [None] * page.tabs.count()
        add_settings_tab(page.tabs, "Background", "background", self.create_background_page)
        add_settings_tab(
            page.tabs, "Screensaver", "screensaver",
            lambda: module_page(self.shell, "screensaver", lambda: ScreensaverSettingsWidget(self.shell)),
        )
        self.add_section_tabs("sound_display", page.tabs, [*keys, "background", "screensaver"])
        return page

    def create_performance_page(self):
        """Build the Performance page, or its notice when the module is off."""
        return module_page(self.shell, "performance", lambda: PerformanceSettingsWidget(self.shell))

    def create_titans_cast_page(self):
        """Build the Titans Cast page, or its notice when the module is off."""
        return module_page(self.shell, "titans_cast", lambda: TitansCastSettingsWidget(self.shell))

    def create_applications_container(self):
        """Build the tabbed Applications container (apps, Titans Cast and performance)."""
        tabs = QTabWidget()
        tabs.setStyleSheet(tab_widget_stylesheet(self.shell.get_theme_color()))
        add_settings_tab(tabs, "Applications", "applications", self.create_apps_page)
        add_settings_tab(tabs, "Titans Cast", "titans_cast", self.create_titans_cast_page)
        add_settings_tab(tabs, "Performance", "performance", self.create_performance_page)
        self.add_section_tabs("applications", tabs, [None, "titans_cast", "performance"])
        return tabs

    def create_general_container(self):
        """Build the tabbed General container holding all General sub-pages."""
        theme_color = self.shell.get_theme_color() if hasattr(self.shell, 'get_theme_color') else "#DC143C"
        self.general_tabs = QTabWidget()
        self.general_tabs.setStyleSheet(tab_widget_stylesheet(theme_color))
        for label, key, build_page in self.general_subsections:
            self.general_tabs.addTab(build_settings_page(build_page, key, in_tab=True), label.replace("&", "&&"))
        self.add_section_tabs(
            "general", self.general_tabs, [key for _label, key, _build in self.general_subsections]
        )
        return self.general_tabs

    def focus_current_menu_item(self):
        """Give keyboard focus to the sidebar button for the visible page."""
        if self.nav_buttons:
            self.nav_buttons[self.pages.currentIndex()].setFocus()

    # --- TAB 1: General ---
    def create_general_page(self):
        """Build the General card with Control Centre and navigation sound settings."""
        card = QWidget()
        card.setObjectName("settingsCard")
        card.setStyleSheet("""
            QWidget#settingsCard {
                background-color: rgba(22, 22, 22, 200);
                border: 1px solid rgba(255, 255, 255, 30);
                border-radius: 14px;
            }
        """)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(35, 35, 35, 35)
        layout.setSpacing(20)

        title = QLabel("General Settings")
        title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold; border: none;")
        layout.addWidget(title)

        desc = QLabel("Configure basic shell behavior or switch to the Advanced Menu using the sidebar control.")
        desc.setStyleSheet("color: #888888; font-size: 14px; border: none;")
        layout.addWidget(desc)
        layout.addWidget(NavigationSoundCard(self.shell))
        layout.addStretch()
        return card

    # --- TAB 2: Background ---
    def create_background_page(self):
        """Build the Background card for choosing and saving the looping video."""
        from Application.ui.dialogs.file_picker import ControllerFileDialog

        theme_color = self.shell.get_theme_color() if hasattr(self.shell, 'get_theme_color') else "#DC143C"
        card = QWidget()
        card.setObjectName("settingsCard")
        card.setStyleSheet("""
            QWidget#settingsCard {
                background-color: rgba(22, 22, 22, 200);
                border: 1px solid rgba(255, 255, 255, 30);
                border-radius: 14px;
            }
        """)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(35, 35, 35, 35)
        layout.setSpacing(20)

        title = QLabel("Background Video")
        title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold; border: none;")
        layout.addWidget(title)

        desc = QLabel("Select a video file (.mp4, .avi, .mkv) to loop in the background of your shell.")
        desc.setStyleSheet("color: #888888; font-size: 14px; border: none;")
        layout.addWidget(desc)

        form = QFormLayout()
        form.setVerticalSpacing(15)

        bg_input = QLineEdit(self.shell.config.get("_background_path", str(DEFAULT_VIDEO_PATH)))
        bg_input.setStyleSheet("background-color: rgba(40, 40, 40, 200); color: white; padding: 10px; border-radius: 6px; font-size: 14px; border: 1px solid rgba(255, 255, 255, 25);")
        bg_browse_btn = QPushButton("Browse...")
        bg_browse_btn.setStyleSheet("background-color: rgba(60, 60, 60, 200); color: white; padding: 10px 18px; border-radius: 6px; font-weight: bold;")

        def browse_background():
            """Open a controller-friendly file picker for the background video."""
            file_path, _ = ControllerFileDialog.get_open_file_name(
                self, "Select Background Video", str(Path.home()), "Video Files (*.mp4 *.avi *.mkv);;All Files (*)"
            )
            if file_path:
                bg_input.setText(file_path)

        bg_browse_btn.clicked.connect(browse_background)
        row = QHBoxLayout()
        row.addWidget(bg_input)
        row.addWidget(bg_browse_btn)
        form.addRow(QLabel("Video Path:"), row)

        save_btn = QPushButton("Save Background")
        save_btn.setStyleSheet(f"background-color: {theme_color}; color: white; padding: 12px 24px; font-weight: bold; border-radius: 8px; font-size: 15px;")

        def save_bg():
            """Save the background video path and reinitialize the video backdrop."""
            new_path = bg_input.text().strip()
            self.shell.config["_background_path"] = new_path
            self.shell.save_config_file()
            self.shell.init_video_background()
            log_info(f"Basic Settings: Updated background video path to '{new_path}'")
            QMessageBox.information(self, "Success", "Background video updated!")

        save_btn.clicked.connect(save_bg)
        layout.addLayout(form)
        layout.addWidget(save_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
        return card

    # --- TAB 3: Applications ---
    def create_apps_page(self):
        """Build the Applications card for adding or removing carousel apps."""
        theme_color = self.shell.get_theme_color() if hasattr(self.shell, 'get_theme_color') else "#DC143C"
        card = QWidget()
        card.setObjectName("settingsCard")
        card.setStyleSheet("""
            QWidget#settingsCard {
                background-color: rgba(22, 22, 22, 200);
                border: 1px solid rgba(255, 255, 255, 30);
                border-radius: 14px;
            }
        """)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(35, 35, 35, 35)
        layout.setSpacing(18)

        title = QLabel("Applications")
        title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold; border: none;")
        layout.addWidget(title)

        desc = QLabel("Manage your games and media apps shown on the main shell carousel.")
        desc.setStyleSheet("color: #888888; font-size: 14px; border: none;")
        layout.addWidget(desc)

        list_widget = QListWidget()
        list_widget.setStyleSheet("background-color: rgba(30, 30, 30, 200); color: white; font-size: 16px; border: 1px solid rgba(255, 255, 255, 30); border-radius: 8px; padding: 6px;")
        for name in self.shell.config.keys():
            if not name.startswith("_"):
                list_widget.addItem(name)
        layout.addWidget(list_widget)

        btn_layout = QHBoxLayout()
        add_btn = QPushButton("+ Add Application")
        add_btn.setStyleSheet(f"background-color: {theme_color}; color: white; padding: 10px 20px; font-weight: bold; border-radius: 8px;")
        del_btn = QPushButton("Remove Selected")
        del_btn.setStyleSheet("background-color: rgba(65, 65, 65, 200); color: white; padding: 10px 20px; font-weight: bold; border-radius: 8px;")
        btn_layout.addWidget(add_btn)
        btn_layout.addWidget(del_btn)
        btn_layout.addStretch()
        layout.addLayout(btn_layout)

        def add_app():
            """Open the application editor and add the new app to the shell config."""
            from Application.ui.dialogs.app_editor import ApplicationEditorDialog
            editor = ApplicationEditorDialog(self.dialog or self.shell)
            if editor.exec() == 1:
                name, data = editor.get_data()
                if name:
                    self.shell.config[name] = data
                    self.shell.save_config_file()
                    list_widget.addItem(name)
                    self.shell.refresh_applications_view()
                    log_info(f"Basic Settings: Added application '{name}'")

        def del_app():
            """Remove the selected application after confirmation."""
            current_item = list_widget.currentItem()
            if not current_item:
                return
            name = current_item.text()
            if QMessageBox.question(self, "Delete", f"Remove '{name}'?") == QMessageBox.StandardButton.Yes:
                del self.shell.config[name]
                self.shell.save_config_file()
                list_widget.takeItem(list_widget.row(current_item))
                self.shell.refresh_applications_view()
                log_info(f"Basic Settings: Removed application '{name}'")

        add_btn.clicked.connect(add_app)
        del_btn.clicked.connect(del_app)
        return card

    # --- TAB 4: Basic Theme ---
    def create_theme_page(self):
        """Build the Theme card for picking the accent color and corner style."""
        theme_color = self.shell.get_theme_color() if hasattr(self.shell, 'get_theme_color') else "#DC143C"
        card = QWidget()
        card.setObjectName("settingsCard")
        card.setStyleSheet("""
            QWidget#settingsCard {
                background-color: rgba(22, 22, 22, 200);
                border: 1px solid rgba(255, 255, 255, 30);
                border-radius: 14px;
            }
        """)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(35, 35, 35, 35)
        layout.setSpacing(20)

        title = QLabel("Theme & Colors")
        title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold; border: none;")
        layout.addWidget(title)

        desc = QLabel("Select an accent color and rounded or sharp corners for buttons, borders, and tabs.")
        desc.setStyleSheet("color: #888888; font-size: 14px; border: none;")
        layout.addWidget(desc)

        form = QFormLayout()
        form.setVerticalSpacing(15)

        theme_combo = QComboBox()
        theme_combo.setStyleSheet("background-color: rgba(40, 40, 40, 200); color: white; padding: 10px; font-size: 14px; border: 1px solid rgba(255, 255, 255, 25); border-radius: 6px;")
        theme_combo.addItems(theme_names(self.shell.config))
        theme_combo.setCurrentText(self.shell.config.get("_theme", "Crimson Red"))

        form.addRow(QLabel("Theme Color:"), theme_combo)

        corner_combo = QComboBox()
        corner_combo.setStyleSheet(theme_combo.styleSheet())
        corner_combo.addItems(list(corner_style.CORNER_STYLES))
        corner_combo.setCurrentText(self.shell.config.get("_corner_style", corner_style.ROUNDED))
        form.addRow(QLabel("Corner Style:"), corner_combo)

        save_btn = QPushButton("Save Theme")
        save_btn.setStyleSheet(f"background-color: {theme_color}; color: white; padding: 12px 24px; font-weight: bold; border-radius: 8px; font-size: 15px;")

        def save_theme():
            """Apply and persist the chosen theme color and corner style."""
            selected_theme = theme_combo.currentText()
            self.shell.config["_theme"] = selected_theme
            self.shell.config["_corner_style"] = corner_combo.currentText()
            corner_style.set_corner_style(corner_combo.currentText())
            self.shell.save_config_file()
            self.shell.apply_accessibility_settings()
            self.shell.refresh_applications_view()
            update_tab_styles(self, self.shell.get_theme_color())
            log_info(f"Basic Settings: Saved theme color '{selected_theme}'")
            QMessageBox.information(self, "Success", "Theme updated!")

        save_btn.clicked.connect(save_theme)
        layout.addLayout(form)
        layout.addWidget(save_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
        return card
