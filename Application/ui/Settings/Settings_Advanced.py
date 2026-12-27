# -*- coding: utf-8 -*-
from pathlib import Path
from datetime import datetime, timezone
import json
import os
import signal
import threading
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLineEdit,
    QPushButton, QCheckBox, QMessageBox, QStackedWidget,
    QListWidget, QComboBox, QCompleter, QLabel, QScrollArea,
    QTextEdit, QTabWidget, QColorDialog, QTabBar, QToolButton, QStyle, QStyleOptionTab, QStylePainter
)
from PyQt6.QtCore import Qt, QProcess, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor, QIcon

from Application.core.config import DEFAULT_VIDEO_PATH
from Application.core import corner_style
from Application.core.theme_files import theme_names
from Application.ui.Settings.controller_focus import SettingsFocusOverlay
from Application.ui.Settings.tab_style import tab_widget_stylesheet, update_tab_styles
from Application.ui.Settings.ModulesSettings import module_page
from Application.ui.Settings.sidebar import SidebarNav
from Application.ui.Settings.section_tabs import SectionTabsMixin
from Application.ui.Settings.module_recovery import add_settings_tab, build_settings_page, settings_widget
from Application.core.time_sync import (
    COUNTRY_TIMEZONES, available_timezones, configured_timezone, effective_offset, fetch_ntp_time,
    timezone_offset_hours,
)
from Application.ui.Settings.DebugLogging import (
    LOG_FILE,
    debug_logging,
    log_info,
    log_warning,
)

ControllerSettingsWidget = settings_widget("Application.ui.Settings.ControllerSettings", "ControllerSettingsWidget")
OverlaySettingsWidget = settings_widget("Application.ui.Settings.OverlaySettings", "OverlaySettingsWidget")
PerformanceSettingsWidget = settings_widget("Application.ui.Settings.PerformanceSettings", "PerformanceSettingsWidget")
SoundDisplaySettingsWidget = settings_widget("Application.ui.Settings.SoundDisplaySettings", "SoundDisplaySettingsWidget")
NetworkSettingsWidget = settings_widget("Application.ui.Settings.NetworkSettings", "NetworkSettingsWidget")
JellyfinPassthroughSettingsWidget = settings_widget("Application.ui.Settings.JellyfinPassthroughSettings", "JellyfinPassthroughSettingsWidget")
NavigationSoundCard = settings_widget("Application.ui.Settings.NavigationSoundSettings", "NavigationSoundCard")
BluetoothSettingsWidget = settings_widget("Application.ui.Settings.BluetoothSettings", "BluetoothSettingsWidget")
WeatherSettingsWidget = settings_widget("Application.ui.Settings.WeatherSettings", "WeatherSettingsWidget")
TaskManagerWidget = settings_widget("Application.ui.Settings.TaskManager.TaskManagerWidget", "TaskManagerWidget")
UninstallAppsWidget = settings_widget("Application.ui.Settings.UninstallApps", "UninstallAppsWidget")
UserSessionsTabs = settings_widget("Application.ui.Settings.UserNotificationStorageSettings", "UserSessionsTabs")
NotificationSettingsWidget = settings_widget("Application.ui.Settings.UserNotificationStorageSettings", "NotificationSettingsWidget")
NotificationInboxWidget = settings_widget("Application.ui.Settings.NotificationInboxWidget", "NotificationInboxWidget")
AccessibilitySettingsWidget = settings_widget("Application.ui.Settings.AccessibilitySettingsWidget", "AccessibilitySettingsWidget")
HomeProfilesWidget = settings_widget("Application.ui.Settings.HomeProfilesWidget", "HomeProfilesWidget")
ButtonStyleWidget = settings_widget("Application.ui.Settings.ButtonStyleWidget", "ButtonStyleWidget")
ThemeSharingWidget = settings_widget("Application.ui.Settings.ThemeSharingWidget", "ThemeSharingWidget")
StartupScreenSettingsWidget = settings_widget("Application.ui.Settings.StartupScreenSettings", "StartupScreenSettingsWidget")
BrowserSettingsWidget = settings_widget("Application.ui.Settings.BrowserSettingsWidget", "BrowserSettingsWidget")
ScreensaverSettingsWidget = settings_widget("Application.ui.Settings.ScreensaverSettings", "ScreensaverSettingsWidget")
KdeConnectSettingsWidget = settings_widget("Application.ui.Settings.KdeConnectSettings", "KdeConnectSettingsWidget")
TitansCastSettingsWidget = settings_widget("Application.ui.Settings.TitansCastSettings", "TitansCastSettingsWidget")
ModulesSettingsWidget = settings_widget("Application.ui.Settings.ModulesSettings", "ModulesSettingsWidget")
AboutDeviceWidget = settings_widget("Application.ui.Settings.About Device.AboutDeviceSettings", "AboutDeviceWidget")

class MenuNavButton(QPushButton):
    def __init__(self, text, parent=None):
        """Create a sidebar navigation button with a pointing-hand cursor."""
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)


class OverflowTabBar(QTabBar):
    def _tab_viewport(self):
        """Return the rectangle available for tabs, excluding scroll arrows.

        Finds the visible left/right scroll buttons and trims the bar rect
        so tabs are never painted underneath them.
        """
        viewport = self.rect()
        buttons = [
            button for button in self.findChildren(QToolButton)
            if button.isVisible() and button.arrowType() in (Qt.ArrowType.LeftArrow, Qt.ArrowType.RightArrow)
        ]
        if buttons:
            left = min(button.geometry().left() for button in buttons)
            right = max(button.geometry().right() for button in buttons)
            if left + right < self.width():
                viewport.setLeft(right + 1)
            else:
                viewport.setRight(left - 1)
        return viewport

    def _displayed_tabs(self):
        """Map tab indexes to the rectangles actually visible in the viewport.

        Fully visible tabs keep their own rects; when none fit, the widest
        partially visible tab (or the current tab) is kept usable in a
        shortened rect so the bar never becomes unclickable.
        """
        viewport = self._tab_viewport()
        visible = {}
        partial = []
        for index in range(self.count()):
            if not self.isTabVisible(index):
                continue
            rect = self.tabRect(index)
            intersection = rect.intersected(viewport)
            if intersection == rect and not rect.isEmpty():
                visible[index] = rect
            elif not intersection.isEmpty():
                partial.append((intersection.width(), index, intersection))
        # Keep one shortened tab usable when the viewport is narrower than every tab.
        if not visible and partial:
            _, index, rect = max(partial, key=lambda item: item[0])
            visible[index] = rect
        elif not visible and not viewport.isEmpty() and self.currentIndex() >= 0:
            visible[self.currentIndex()] = viewport
        return visible

    def paintEvent(self, event):
        """Paint only the displayed tabs, eliding labels of shortened tabs.

        Draws the selected tab last so it overlaps its neighbours correctly.
        """
        painter = QStylePainter(self)
        visible = self._displayed_tabs()
        selected = self.currentIndex()
        for index in [i for i in range(self.count()) if i != selected] + [selected]:
            if index not in visible:
                continue
            option = QStyleOptionTab()
            self.initStyleOption(option, index)
            if option.rect != visible[index]:
                option.rect = visible[index]
                option.text = self.fontMetrics().elidedText(
                    option.text, Qt.TextElideMode.ElideRight, max(0, option.rect.width() - 44)
                )
            painter.drawControl(QStyle.ControlElement.CE_TabBarTab, option)

    def mousePressEvent(self, event):
        """Route clicks to the tab drawn at the click position.

        Selects the displayed tab when the shortened rects differ from the
        logical tab rects, and swallows clicks on tabs that are not shown.
        """
        position = event.position().toPoint()
        index = self.tabAt(position)
        visible = self._displayed_tabs()
        if index < 0:
            for displayed_index, rect in visible.items():
                if rect.contains(position):
                    self.setCurrentIndex(displayed_index)
                    event.accept()
                    return
        elif index not in visible or not visible[index].contains(position):
            event.accept()
            return
        super().mousePressEvent(event)


MAX_TERMINAL_COMMAND_HISTORY = 500
MAX_TERMINAL_COMMAND_OUTPUT_CHARS = 64 * 1024
MAX_TERMINAL_VIEW_BLOCKS = 1000
MAX_LOG_VIEW_BLOCKS = 2000


class TerminalCommandInput(QLineEdit):
    def __init__(self, history, parent=None):
        """Create the terminal input bound to a shared command history list."""
        super().__init__(parent)
        self.history = history
        self.reset_history_navigation()

    def reset_history_navigation(self):
        """Point history navigation past the newest entry and clear the draft."""
        self.history_index = len(self.history)
        self.draft = ""

    def remember_command(self, command):
        """Append an executed command to the history and reset navigation."""
        self.history.append(command)
        del self.history[:-MAX_TERMINAL_COMMAND_HISTORY]
        self.reset_history_navigation()

    def keyPressEvent(self, event):
        """Browse the command history with the Up and Down arrow keys.

        Preserves the in-progress draft text when stepping back from the
        newest position and restores it when navigating forward again.
        """
        if event.modifiers() == Qt.KeyboardModifier.NoModifier and self.history:
            if event.key() == Qt.Key.Key_Up:
                if self.history_index == len(self.history):
                    self.draft = self.text()
                if self.history_index > 0:
                    self.history_index -= 1
                    self.setText(self.history[self.history_index])
                return
            if event.key() == Qt.Key.Key_Down:
                if self.history_index < len(self.history):
                    self.history_index += 1
                    self.setText(
                        self.draft if self.history_index == len(self.history)
                        else self.history[self.history_index]
                    )
                return
        super().keyPressEvent(event)


class ApplicationLogView(QTextEdit):
    def __init__(self, level, parent=None):
        """Create a log view that only displays entries of the given level."""
        super().__init__(parent)
        self.level = level
        self.document().setMaximumBlockCount(MAX_LOG_VIEW_BLOCKS)

    @pyqtSlot(dict)
    def append_log_entry(self, entry):
        """Append a matching-level log entry and keep the view scrolled to the end."""
        if entry.get("level") != self.level:
            return
        detail_str = f"\n       ↳ {entry['details']}" if entry.get("details") else ""
        self.append(f"[{entry['timestamp']}] {entry['message']}{detail_str}")
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())


class AdvancedSettingsWidget(QWidget, SectionTabsMixin):
    log_entry_received = pyqtSignal(dict)

    def __init__(
        self, parent_shell, dialog_instance=None, on_toggle_advanced=None,
        initial_section="general"
    ):
        """Build the Advanced settings menu for Titans Shell.

        Assembles the sidebar of section buttons, the stacked content pages
        (including the extra advanced-only sections), and the Basic Menu
        toggle, then switches to the requested initial section.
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

        menu_header = QLabel("SETTINGS (ADVANCED)")
        menu_header.setStyleSheet("""
            color: rgba(255, 255, 255, 140);
            font-size: 14px;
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
            ("Power", "power", self.create_power_page),
            ("Date & Time", "ntp", self.create_ntp_page),
            ("Weather", "weather", lambda: module_page(self.shell, "weather", lambda: WeatherSettingsWidget(self.shell))),
            ("Notifications", "notifications", lambda: NotificationSettingsWidget(self.shell)),
            ("Accessibility", "accessibility", lambda: AccessibilitySettingsWidget(self.shell)),
        ]
        # Ordered from most to least important; pages are built from this same list.
        self.sections = [
            ("⚙  General", "general", self.create_general_container),
            ("🎛  Display & Sound", "sound_display", self.create_display_container),
            ("🌐  Network", "network", lambda: NetworkSettingsWidget(self.shell, advanced=True)),
            ("🔵  Bluetooth", "bluetooth", lambda: module_page(self.shell, "bluetooth", lambda: BluetoothSettingsWidget(self.shell))),
            ("📱  KDE Connect", "kde_connect", lambda: module_page(self.shell, "kde_connect", lambda: KdeConnectSettingsWidget(self.shell))),
            ("🎮  Controller", "controller", lambda: module_page(self.shell, "controller", lambda: ControllerSettingsWidget(self.shell))),
            ("🚀  Applications", "applications", self.create_applications_container),
            ("🏠  Home Screen", "home_profiles", lambda: HomeProfilesWidget(self.shell)),
            ("🧩  Modules", "modules", lambda: ModulesSettingsWidget(self.shell)),
            ("📊  Task Manager", "task_manager", lambda: module_page(self.shell, "task_manager", lambda: TaskManagerWidget(self.shell))),
            ("👤  Users", "users", lambda: UserSessionsTabs(self.shell)),
            ("📬  Notification Inbox", "notification_inbox", lambda: module_page(self.shell, "notifications", lambda: NotificationInboxWidget(self.shell), section="notification_inbox")),
            ("📋  Logging", "logging", self.create_logging_page),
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

        # Sidebar Toggle Button (switches back to Basic Menu)
        self.mode_toggle_btn = QPushButton("Basic Menu")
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
        """Ask the host dialog to switch from the Advanced to the Basic menu."""
        if self.on_toggle_advanced:
            self.on_toggle_advanced(False)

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

    def create_general_container(self):
        """Build the tabbed General container with an overflow-aware tab bar."""
        theme_color = self.shell.get_theme_color() if hasattr(self.shell, 'get_theme_color') else "#DC143C"
        self.general_tabs = QTabWidget()
        self.general_tabs.setTabBar(OverflowTabBar())
        self.general_tabs.setStyleSheet(tab_widget_stylesheet(theme_color))
        tab_bar = self.general_tabs.tabBar()
        tab_bar.setUsesScrollButtons(True)
        tab_bar.setElideMode(Qt.TextElideMode.ElideNone)
        tab_bar.setStyleSheet("""
            QTabBar::scroller { width: 56px; }
            QToolButton {
                background-color: #333333;
                color: white;
                border: 1px solid #777777;
            }
            QToolButton:hover { background-color: #555555; }
            QToolButton:disabled { color: #777777; }
        """)
        for label, key, build_page in self.general_subsections:
            self.general_tabs.addTab(build_settings_page(build_page, key, in_tab=True), label.replace("&", "&&"))
        self.add_section_tabs(
            "general", self.general_tabs, [key for _label, key, _build in self.general_subsections]
        )
        return self.general_tabs

    def create_applications_container(self):
        """Build the tabbed Applications container (profiles, icons, uninstall, Jellyfin audio, Titans Cast, performance, module)."""
        theme_color = self.shell.get_theme_color() if hasattr(self.shell, 'get_theme_color') else "#DC143C"
        tabs = QTabWidget()
        tabs.setStyleSheet(tab_widget_stylesheet(theme_color))
        add_settings_tab(tabs, "Applications", "applications", self.create_apps_page)
        add_settings_tab(tabs, "App Icons", "app_icons", self.create_icons_page)
        add_settings_tab(tabs, "Uninstall Apps", "uninstall_apps", lambda: UninstallAppsWidget(self.shell))
        add_settings_tab(tabs, "Jellyfin Audio", "jellyfin_audio", lambda: module_page(self.shell, "jellyfin_audio", lambda: JellyfinPassthroughSettingsWidget(self.shell)))
        add_settings_tab(tabs, "Titans Cast", "titans_cast", self.create_titans_cast_page)
        add_settings_tab(tabs, "Performance", "performance", self.create_performance_page)
        add_settings_tab(tabs, "Applications Module", "applications_module", self.create_applications_module_page)
        self.add_section_tabs("applications", tabs, [None, None, None, "jellyfin_audio", "titans_cast", "performance", None])
        return tabs

    def create_applications_module_page(self):
        """Build the card that toggles the Applications module on or off."""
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

        title = QLabel("Applications Module")
        title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold; border: none;")
        layout.addWidget(title)

        desc = QLabel(
            "Adds the Home and Applications tabs to the top of the home screen, where apps can be "
            "browsed, installed and uninstalled. When disabled, both tabs are hidden and only the "
            "shell view is shown."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #888888; font-size: 14px; border: none;")
        layout.addWidget(desc)

        checkbox = QCheckBox("Enable the Applications module")
        checkbox.setStyleSheet("color: white; font-size: 16px; border: none;")
        checkbox.setChecked(self.shell.applications_module_enabled())

        def toggle(checked):
            """Persist the Applications module state and apply it to the shell."""
            self.shell.config["_module_applications"] = checked
            self.shell.save_config_file()
            self.shell.apply_applications_module()
            log_info(f"Applications module {'enabled' if checked else 'disabled'}")

        checkbox.toggled.connect(toggle)
        layout.addWidget(checkbox)
        layout.addStretch()
        return card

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

        title = QLabel("General Settings (Advanced)")
        title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold; border: none;")
        layout.addWidget(title)

        desc = QLabel("Advanced mode is enabled. Use the sidebar button to switch back to the Basic Menu.")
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

        desc = QLabel("Specify the exact file path to a background video loop.")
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
        bg_row = QHBoxLayout()
        bg_row.addWidget(bg_input)
        bg_row.addWidget(bg_browse_btn)
        form.addRow(QLabel("Video Path:"), bg_row)

        save_bg_btn = QPushButton("Save Background")
        save_bg_btn.setStyleSheet(f"background-color: {theme_color}; color: white; padding: 12px 24px; font-weight: bold; border-radius: 8px; font-size: 15px;")

        def save_bg_path():
            """Save the background video path and reinitialize the video backdrop."""
            new_path = bg_input.text().strip()
            self.shell.config["_background_path"] = new_path
            self.shell.save_config_file()
            self.shell.init_video_background()
            log_info(f"Advanced Settings: Updated background video path to '{new_path}'")
            QMessageBox.information(self, "Success", "Background video updated successfully!")

        save_bg_btn.clicked.connect(save_bg_path)
        layout.addLayout(form)
        layout.addWidget(save_bg_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
        return card

    # --- TAB 3: Application Profiles ---
    def create_apps_page(self):
        """Build the Application Profiles card for adding, editing, and removing apps."""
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

        title = QLabel("Application Profiles")
        title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold; border: none;")
        layout.addWidget(title)

        desc = QLabel("Configure executable commands, launch arguments, and AntiMicroX controller profiles.")
        desc.setStyleSheet("color: #888888; font-size: 14px; border: none;")
        layout.addWidget(desc)

        list_widget = QListWidget()
        list_widget.setStyleSheet("background-color: rgba(30, 30, 30, 200); color: white; font-size: 16px; border: 1px solid rgba(255, 255, 255, 30); border-radius: 8px; padding: 6px;")
        for name in self.shell.config.keys():
            if not name.startswith("_"):
                list_widget.addItem(name)
        layout.addWidget(list_widget)

        app_btn_layout = QHBoxLayout()
        add_btn = QPushButton("+ Add Application")
        add_btn.setStyleSheet(f"background-color: {theme_color}; color: white; padding: 10px 18px; font-weight: bold; border-radius: 8px;")
        edit_btn = QPushButton("Edit Application")
        edit_btn.setStyleSheet("background-color: rgba(65, 65, 65, 200); color: white; padding: 10px 18px; font-weight: bold; border-radius: 8px;")
        del_btn = QPushButton("Remove Selected")
        del_btn.setStyleSheet("background-color: rgba(55, 55, 55, 200); color: white; padding: 10px 18px; font-weight: bold; border-radius: 8px;")
        app_btn_layout.addWidget(add_btn)
        app_btn_layout.addWidget(edit_btn)
        app_btn_layout.addWidget(del_btn)
        app_btn_layout.addStretch()
        layout.addLayout(app_btn_layout)

        def add_application():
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
                    log_info(f"Advanced Settings: Added application '{name}' (Command: '{data.get('command')}')")

        def edit_application():
            """Edit the selected application profile in the editor dialog.

            Preserves the existing icon path and handles renames by moving
            the entry under the new key in the shell config.
            """
            current_item = list_widget.currentItem()
            if not current_item:
                return
            old_name = current_item.text()
            data = self.shell.config.get(old_name, {})

            from Application.ui.dialogs.app_editor import ApplicationEditorDialog
            editor = ApplicationEditorDialog(
                self.dialog or self.shell,
                title=old_name,
                command=data.get("command", ""),
                arguments=data.get("arguments", ""),
                manage_am=data.get("manage_antimicrox", False),
                profile_path=data.get("profile", ""),
                controller_close_enabled=data.get("controller_close_enabled", False),
                app_type=data.get("type", "application"),
                website_url=data.get("website_url", ""),
                website_display_mode=data.get("website_display_mode", "kiosk"),
            )
            if editor.exec() == 1:
                new_name, new_data = editor.get_data()
                if new_name:
                    new_data["icon_path"] = data.get("icon_path", "")
                    if old_name != new_name:
                        del self.shell.config[old_name]
                    self.shell.config[new_name] = new_data
                    self.shell.save_config_file()
                    current_item.setText(new_name)
                    self.shell.refresh_applications_view()
                    log_info(f"Advanced Settings: Modified application profile '{old_name}' -> '{new_name}'")

        def delete_application():
            """Remove the selected application after confirmation."""
            current_item = list_widget.currentItem()
            if not current_item:
                return
            name = current_item.text()
            confirm = QMessageBox.question(
                self, "Delete Application", f"Remove '{name}' application?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if confirm == QMessageBox.StandardButton.Yes:
                del self.shell.config[name]
                self.shell.save_config_file()
                list_widget.takeItem(list_widget.row(current_item))
                self.shell.refresh_applications_view()
                log_info(f"Advanced Settings: Removed application '{name}'")

        add_btn.clicked.connect(add_application)
        edit_btn.clicked.connect(edit_application)
        del_btn.clicked.connect(delete_application)
        return card

    # --- TAB 4: App Icons & Power Icon ---
    def create_icons_page(self):
        """Build the card that maps custom icons to apps and the power button."""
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
        layout.setSpacing(18)

        title = QLabel("App & Power Icons")
        title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold; border: none;")
        layout.addWidget(title)

        desc = QLabel("Assign custom icon images (.png, .jpg, .ico, .svg) to your applications and the power menu button.")
        desc.setStyleSheet("color: #888888; font-size: 14px; border: none;")
        layout.addWidget(desc)

        icon_form = QFormLayout()
        icon_form.setVerticalSpacing(15)

        app_combo = QComboBox()
        app_combo.setStyleSheet("background-color: rgba(40, 40, 40, 200); color: white; padding: 10px; font-size: 14px; border: 1px solid rgba(255, 255, 255, 25); border-radius: 6px;")
        for name in self.shell.config.keys():
            if not name.startswith("_"):
                app_combo.addItem(name)

        icon_input = QLineEdit()
        icon_input.setStyleSheet("background-color: rgba(40, 40, 40, 200); color: white; padding: 10px; font-size: 14px; border: 1px solid rgba(255, 255, 255, 25); border-radius: 6px;")
        icon_browse_btn = QPushButton("Browse...")
        icon_browse_btn.setStyleSheet("background-color: rgba(60, 60, 60, 200); color: white; padding: 10px 18px; border-radius: 6px; font-weight: bold;")

        def update_icon_path_field(text):
            """Show the stored icon path for the newly selected application."""
            if text and text in self.shell.config:
                icon_input.setText(self.shell.config[text].get("icon_path", ""))

        app_combo.currentTextChanged.connect(update_icon_path_field)
        if app_combo.count() > 0:
            update_icon_path_field(app_combo.currentText())

        def browse_icon():
            """Open a controller-friendly file picker for an application icon."""
            file_path, _ = ControllerFileDialog.get_open_file_name(
                self, "Select Application Icon", str(Path.home()), "Image Files (*.png *.jpg *.ico *.svg);;All Files (*)"
            )
            if file_path:
                icon_input.setText(file_path)

        icon_browse_btn.clicked.connect(browse_icon)

        icon_row = QHBoxLayout()
        icon_row.addWidget(icon_input)
        icon_row.addWidget(icon_browse_btn)

        power_icon_input = QLineEdit(self.shell.config.get("_power_icon_path", ""))
        power_icon_input.setStyleSheet("background-color: rgba(40, 40, 40, 200); color: white; padding: 10px; font-size: 14px; border: 1px solid rgba(255, 255, 255, 25); border-radius: 6px;")
        power_icon_browse_btn = QPushButton("Browse...")
        power_icon_browse_btn.setStyleSheet("background-color: rgba(60, 60, 60, 200); color: white; padding: 10px 18px; border-radius: 6px; font-weight: bold;")

        def browse_power_icon():
            """Open a controller-friendly file picker for the power button icon."""
            file_path, _ = ControllerFileDialog.get_open_file_name(
                self, "Select Power Button Icon", str(Path.home()), "Image Files (*.png *.jpg *.ico *.svg);;All Files (*)"
            )
            if file_path:
                power_icon_input.setText(file_path)

        power_icon_browse_btn.clicked.connect(browse_power_icon)

        power_icon_row = QHBoxLayout()
        power_icon_row.addWidget(power_icon_input)
        power_icon_row.addWidget(power_icon_browse_btn)

        icon_form.addRow(QLabel("Application:"), app_combo)
        icon_form.addRow(QLabel("App Icon Path:"), icon_row)
        icon_form.addRow(QLabel("Power Button Icon:"), power_icon_row)

        save_icon_btn = QPushButton("Save Icon Mappings")
        save_icon_btn.setStyleSheet(f"background-color: {theme_color}; color: white; padding: 12px 24px; font-weight: bold; border-radius: 8px; font-size: 15px;")

        def save_app_icon():
            """Save the app and power icon paths, then refresh the shell views."""
            app_name = app_combo.currentText()
            if app_name in self.shell.config:
                self.shell.config[app_name]["icon_path"] = icon_input.text().strip()
            self.shell.config["_power_icon_path"] = power_icon_input.text().strip()

            self.shell.save_config_file()
            self.shell.refresh_applications_view()
            self.shell.update_power_button_display()
            log_info(f"Advanced Settings: Updated icon mappings (App='{app_name}', Power Icon='{power_icon_input.text().strip()}')")
            QMessageBox.information(self, "Success", "Icon mappings updated successfully!")

        save_icon_btn.clicked.connect(save_app_icon)
        layout.addLayout(icon_form)
        layout.addWidget(save_icon_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
        return card

    # --- TAB 5: Theme colour, corners and animation ---
    def create_theme_page(self):
        """Build the Theme card for accent color, hex override, corners, and effects."""
        theme_color = self.shell.get_theme_color() if hasattr(self.shell, 'get_theme_color') else "#DC143C"
        field_style = "background-color: rgba(40, 40, 40, 200); color: white; padding: 10px; font-size: 14px; border: 1px solid rgba(255, 255, 255, 25); border-radius: 6px;"

        scroll, card, layout = self._settings_card(
            "Theme & Style",
            "Customize the accent color, corner style, and animations. Button looks live in the Buttons tab.",
        )

        theme_form = QFormLayout()
        theme_form.setVerticalSpacing(12)

        theme_combo = QComboBox()
        theme_combo.setStyleSheet(field_style)
        theme_combo.addItems(theme_names(self.shell.config))
        theme_combo.setCurrentText(self.shell.config.get("_theme", "Crimson Red"))

        hex_input = QLineEdit()
        hex_input.setStyleSheet(field_style)

        corner_combo = QComboBox()
        corner_combo.setStyleSheet(field_style)
        corner_combo.addItems(list(corner_style.CORNER_STYLES))
        corner_combo.setCurrentText(self.shell.config.get("_corner_style", corner_style.ROUNDED))

        anim_checkbox = QCheckBox("Enable Hover & Click Animations")
        anim_checkbox.setStyleSheet("color: white; font-size: 15px; border: none;")
        anim_checkbox.setChecked(self.shell.config.get("_enable_animations", True))

        glitch_checkbox = QCheckBox("Enable Glitch Effect (Cyberpunk Jitter)")
        glitch_checkbox.setStyleSheet("color: white; font-size: 15px; border: none;")
        glitch_checkbox.setChecked(self.shell.config.get("_enable_glitch", False))

        def update_hex_field(theme_name):
            """Load the stored custom hex color for the selected theme."""
            custom_colors = self.shell.config.get("_custom_colors", {})
            hex_input.setText(custom_colors.get(theme_name, "#DC143C"))

        theme_combo.currentTextChanged.connect(update_hex_field)
        update_hex_field(theme_combo.currentText())

        theme_form.addRow(QLabel("Theme Style:"), theme_combo)
        theme_form.addRow(QLabel("Theme Hex Color:"), hex_input)
        theme_form.addRow(QLabel("Corner Style:"), corner_combo)
        theme_form.addRow(anim_checkbox)
        theme_form.addRow(glitch_checkbox)

        save_theme_btn = QPushButton("Save Theme")

        def update_save_button_color(color):
            """Restyle the save button to preview the given accent color."""
            save_theme_btn.setStyleSheet(f"background-color: {color}; color: white; padding: 12px 24px; font-weight: bold; border-radius: 8px; font-size: 15px;")

        update_save_button_color(theme_color)

        def save_shell_theme():
            """Validate and persist the theme, custom hex color, corners, and effects.

            Rejects invalid or non-opaque hex colors, saves everything to the
            shell config, then reapplies styling across the shell UI.
            """
            selected_theme = theme_combo.currentText()
            custom_hex = hex_input.text().strip()
            color = QColor(custom_hex)
            if not color.isValid() or color.alpha() != 255:
                QMessageBox.warning(self, "Invalid Theme Color", "Enter a valid opaque theme color, such as #DC143C.")
                return
            enable_anim = anim_checkbox.isChecked()
            enable_glitch = glitch_checkbox.isChecked()

            self.shell.config["_theme"] = selected_theme
            self.shell.config["_corner_style"] = corner_combo.currentText()
            self.shell.config["_enable_animations"] = enable_anim
            self.shell.config["_enable_glitch"] = enable_glitch
            if "_custom_colors" not in self.shell.config:
                self.shell.config["_custom_colors"] = {}
            self.shell.config["_custom_colors"][selected_theme] = custom_hex

            self.shell.save_config_file()
            self.shell.apply_accessibility_settings()
            corner_style.set_corner_style(corner_combo.currentText())
            self.shell.refresh_applications_view()
            update_tab_styles(self, self.shell.get_theme_color())
            update_save_button_color(color.name())
            log_info(f"Advanced Settings: Saved theme '{selected_theme}', hex '{custom_hex}', corners '{corner_combo.currentText()}', anim={enable_anim}, glitch={enable_glitch}")
            QMessageBox.information(self, "Success", "Theme settings saved successfully!")

        save_theme_btn.clicked.connect(save_shell_theme)
        layout.addLayout(theme_form)
        layout.addWidget(save_theme_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()

        scroll.setWidget(card)
        return scroll

    # --- TAB 5b: Power commands ---
    def create_power_page(self):
        """Build the Power card for editing shutdown, sleep, and restart commands."""
        theme_color = self.shell.get_theme_color() if hasattr(self.shell, 'get_theme_color') else "#DC143C"
        field_style = "background-color: rgba(40, 40, 40, 200); color: white; padding: 10px; font-size: 14px; border: 1px solid rgba(255, 255, 255, 25); border-radius: 6px;"

        scroll, card, layout = self._settings_card(
            "Power",
            "Set the commands used by the shell's shutdown, sleep, and restart actions.",
        )

        power_cmd_input = QLineEdit(self.shell.config.get("_power_command", "systemctl poweroff"))
        sleep_cmd_input = QLineEdit(self.shell.config.get("_sleep_command", "systemctl suspend"))
        restart_cmd_input = QLineEdit(self.shell.config.get("_restart_command", "systemctl reboot"))
        for field in (power_cmd_input, sleep_cmd_input, restart_cmd_input):
            field.setStyleSheet(field_style)

        form = QFormLayout()
        form.setVerticalSpacing(12)
        form.addRow(QLabel("Shutdown Command:"), power_cmd_input)
        form.addRow(QLabel("Sleep Command:"), sleep_cmd_input)
        form.addRow(QLabel("Restart Command:"), restart_cmd_input)

        save_btn = QPushButton("Save Power Settings")
        save_btn.setStyleSheet(f"background-color: {theme_color}; color: white; padding: 12px 24px; font-weight: bold; border-radius: 8px; font-size: 15px;")

        def save_power():
            """Persist the shutdown, sleep, and restart commands to the shell config."""
            self.shell.config["_power_command"] = power_cmd_input.text().strip()
            self.shell.config["_sleep_command"] = sleep_cmd_input.text().strip()
            self.shell.config["_restart_command"] = restart_cmd_input.text().strip()
            self.shell.save_config_file()
            log_info("Advanced Settings: Saved power commands")
            QMessageBox.information(self, "Success", "Power settings saved successfully!")

        save_btn.clicked.connect(save_power)
        layout.addLayout(form)
        layout.addWidget(save_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()

        scroll.setWidget(card)
        return scroll

    @staticmethod
    def _settings_card(title_text, description_text):
        """Create a scrollable settings card with a title and description.

        Returns the scroll area, card widget, and card layout so callers
        can add their own controls and finish with scroll.setWidget(card).
        """
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("background: transparent; border: none;")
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
        title = QLabel(title_text)
        title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold; border: none;")
        layout.addWidget(title)
        desc = QLabel(description_text)
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #888888; font-size: 14px; border: none;")
        layout.addWidget(desc)
        return scroll, card, layout

    # --- TAB 6: Date & Time ---
    def create_ntp_page(self):
        """Build the Date & Time card for NTP, time zone, and format settings."""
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

        title = QLabel("Date & Time")
        title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold; border: none;")
        layout.addWidget(title)

        desc = QLabel("Configure network time synchronization, time format, and country offset.")
        desc.setStyleSheet("color: #888888; font-size: 14px; border: none;")
        layout.addWidget(desc)

        ntp_form = QFormLayout()
        ntp_form.setVerticalSpacing(12)

        country_combo = QComboBox()
        country_combo.setEditable(True)
        country_combo.setStyleSheet("background-color: rgba(40, 40, 40, 200); color: white; padding: 10px; font-size: 14px; border: 1px solid rgba(255, 255, 255, 25); border-radius: 6px;")

        countries_list = [
            "New Zealand", "Australia", "United States", "United Kingdom", "Canada",
            "Germany", "France", "Japan", "Singapore", "Brazil", "India", "South Africa",
            "Argentina", "Austria", "Belgium", "China", "Denmark", "Fiji", "Finland",
            "Greece", "Hong Kong", "Ireland", "Italy", "Malaysia", "Mexico", "Netherlands",
            "Norway", "Philippines", "Poland", "Portugal", "Russia", "South Korea", "Spain",
            "Sweden", "Switzerland", "Taiwan", "Thailand", "Turkey", "Ukraine", "United Arab Emirates"
        ]
        country_combo.addItems(sorted(countries_list))
        country_combo.setCurrentText(self.shell.config.get("_ntp_country", "New Zealand"))

        completer = QCompleter(sorted(countries_list), country_combo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        country_combo.setCompleter(completer)

        server_input = QLineEdit(self.shell.config.get("_ntp_server", "nz.pool.ntp.org"))
        server_input.setStyleSheet("background-color: rgba(40, 40, 40, 200); color: white; padding: 10px; font-size: 14px; border: 1px solid rgba(255, 255, 255, 25); border-radius: 6px;")

        offset_input = QLineEdit(str(self.shell.config.get("_ntp_offset", 12)))
        offset_input.setStyleSheet("background-color: rgba(40, 40, 40, 200); color: white; padding: 10px; font-size: 14px; border: 1px solid rgba(255, 255, 255, 25); border-radius: 6px;")

        timezone_combo = QComboBox()
        timezone_combo.setEditable(True)
        timezone_combo.setStyleSheet("background-color: rgba(40, 40, 40, 200); color: white; padding: 10px; font-size: 14px; border: 1px solid rgba(255, 255, 255, 25); border-radius: 6px;")
        zone_names = sorted(available_timezones())
        timezone_combo.addItems(zone_names)
        timezone_combo.setCurrentText(configured_timezone(self.shell.config))
        zone_completer = QCompleter(zone_names, timezone_combo)
        zone_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        zone_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        timezone_combo.setCompleter(zone_completer)

        auto_dst_checkbox = QCheckBox("Adjust for daylight saving automatically (uses the time zone above)")
        auto_dst_checkbox.setChecked(bool(self.shell.config.get("_ntp_auto_dst", True)))
        auto_dst_checkbox.setStyleSheet("color: white; font-size: 14px;")

        dst_checkbox = QCheckBox("Daylight saving time is active (adds 1 hour to the UTC offset)")
        dst_checkbox.setChecked(bool(self.shell.config.get("_ntp_dst", False)))
        dst_checkbox.setStyleSheet("color: white; font-size: 14px;")

        time_format_combo = QComboBox()
        time_format_combo.setStyleSheet("background-color: rgba(40, 40, 40, 200); color: white; padding: 10px; font-size: 14px; border: 1px solid rgba(255, 255, 255, 25); border-radius: 6px;")
        time_format_combo.addItems(["12-Hour (AM/PM)", "24-Hour"])
        time_format_combo.setCurrentText(self.shell.config.get("_time_format", "12-Hour (AM/PM)"))

        ntp_form.addRow(QLabel("Country Name:"), country_combo)
        ntp_form.addRow(QLabel("NTP Server Address:"), server_input)
        ntp_form.addRow(QLabel("UTC Offset (Hours):"), offset_input)
        ntp_form.addRow(QLabel("Time Zone:"), timezone_combo)
        ntp_form.addRow(QLabel("Automatic Daylight Saving:"), auto_dst_checkbox)
        ntp_form.addRow(QLabel("Manual Daylight Saving:"), dst_checkbox)
        zone_status = QLabel()
        zone_status.setStyleSheet("color: #888888; font-size: 13px;")
        ntp_form.addRow(QLabel(""), zone_status)

        def update_manual_state():
            """Toggle manual offset controls against automatic time-zone DST.

            Enables either the manual offset/DST fields or the time-zone
            combo, and updates the status line with the effective offset.
            """
            automatic = auto_dst_checkbox.isChecked()
            offset_input.setEnabled(not automatic)
            dst_checkbox.setEnabled(not automatic)
            timezone_combo.setEnabled(automatic)
            current = timezone_offset_hours(timezone_combo.currentText().strip())
            if not automatic:
                zone_status.setText("Using the manual UTC offset above.")
            elif current is None:
                zone_status.setText("Unknown time zone - the manual offset will be used instead.")
            else:
                zone_status.setText(f"Current offset for this zone: UTC{current:+g} (daylight saving included).")

        def country_changed(name):
            """Select the default time zone for the chosen country."""
            zone = COUNTRY_TIMEZONES.get(name.strip())
            if zone and zone in zone_names:
                timezone_combo.setCurrentText(zone)

        country_combo.currentTextChanged.connect(country_changed)
        auto_dst_checkbox.toggled.connect(update_manual_state)
        timezone_combo.currentTextChanged.connect(lambda _text: update_manual_state())
        update_manual_state()
        ntp_form.addRow(QLabel("Time Format:"), time_format_combo)

        save_ntp_btn = QPushButton("Save NTP Settings")
        save_ntp_btn.setStyleSheet(f"background-color: {theme_color}; color: white; padding: 12px 24px; font-weight: bold; border-radius: 8px; font-size: 15px;")

        def save_ntp_config():
            """Persist the NTP and region settings, then resync the clock.

            Falls back to a 12-hour UTC offset when the manual value is not
            numeric and fetches fresh NTP time on a background thread.
            """
            self.shell.config["_ntp_country"] = country_combo.currentText().strip()
            self.shell.config["_ntp_server"] = server_input.text().strip()
            self.shell.config["_time_format"] = time_format_combo.currentText()
            self.shell.config["_ntp_dst"] = dst_checkbox.isChecked()
            self.shell.config["_ntp_auto_dst"] = auto_dst_checkbox.isChecked()
            self.shell.config["_ntp_timezone"] = timezone_combo.currentText().strip()
            try:
                self.shell.config["_ntp_offset"] = float(offset_input.text().strip())
            except ValueError:
                self.shell.config["_ntp_offset"] = 12.0

            self.shell.save_config_file()
            log_info(f"Advanced Settings: Updated NTP server='{self.shell.config['_ntp_server']}', country='{self.shell.config['_ntp_country']}', offset={self.shell.config['_ntp_offset']}, dst={self.shell.config['_ntp_dst']}, auto_dst={self.shell.config['_ntp_auto_dst']}, timezone='{self.shell.config['_ntp_timezone']}'")

            def immediate_fetch():
                """Fetch NTP time right away and update the shell clock."""
                t = fetch_ntp_time(self.shell.config["_ntp_server"], effective_offset(self.shell.config))
                if t:
                    self.shell._update_ntp_time(t)
            threading.Thread(target=immediate_fetch, daemon=True).start()

            QMessageBox.information(self, "Success", "NTP and region settings updated successfully!")

        save_ntp_btn.clicked.connect(save_ntp_config)
        layout.addLayout(ntp_form)
        layout.addWidget(save_ntp_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
        return card

    # --- TAB 7: Logging (with Terminal first, then Application Logs) ---
    def create_logging_page(self):
        """Build the Logging card with Terminal, Application Logs, and System Logs tabs.

        Wires up an embedded shell command terminal, per-level views of the
        Titans Shell diagnostic log, and a journalctl-backed system log
        viewer that auto-refreshes every 15 seconds.
        """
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
        layout.setContentsMargins(30, 30, 30, 30)
        layout.setSpacing(14)

        title = QLabel("System & Application Logging")
        title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold; border: none;")
        layout.addWidget(title)

        desc = QLabel("Test commands in the terminal or review real-time application diagnostics and launch operations.")
        desc.setStyleSheet("color: #888888; font-size: 14px; border: none;")
        layout.addWidget(desc)

        # Primary Sub-Tabs inside the Logging page: "Terminal" first, then "Application Logs"
        self.log_main_tabs = QTabWidget()
        self.log_main_tabs.setStyleSheet(tab_widget_stylesheet(theme_color))

        # --- SUB-PAGE 1: Embedded Terminal (Added First) ---
        terminal_container = QWidget()
        terminal_layout = QVBoxLayout(terminal_container)
        terminal_layout.setContentsMargins(15, 15, 15, 15)
        terminal_layout.setSpacing(10)

        terminal_view = QTextEdit()
        terminal_view.setReadOnly(True)
        terminal_view.document().setMaximumBlockCount(MAX_TERMINAL_VIEW_BLOCKS)
        terminal_welcome = "Titans Shell Embedded Terminal initialized.\nType shell commands below and press Enter or click Run.\n\n"
        terminal_view.setPlainText(terminal_welcome)
        terminal_layout.addWidget(terminal_view)

        input_row = QHBoxLayout()
        prompt_label = QLabel("❯")

        if not hasattr(self.shell, "_terminal_command_history"):
            self.shell._terminal_command_history = []
        cmd_input = TerminalCommandInput(self.shell._terminal_command_history)
        cmd_input.setPlaceholderText("Enter shell command (e.g., uname -a, ps aux)...")

        config = self.shell.config
        stored_color = config.get("_terminal_text_color", "#00ff66")
        terminal_color = QColor(stored_color) if isinstance(stored_color, str) else QColor()
        if not terminal_color.isValid() or terminal_color.alpha() != 255:
            log_warning("Invalid terminal text color; using the default.")
            terminal_color = QColor("#00ff66")

        def apply_terminal_color(color):
            """Restyle the terminal view, prompt, and input with the given text color."""
            name = color.name()
            terminal_view.setStyleSheet(f"""
                QTextEdit {{
                    background-color: rgba(10, 10, 10, 245);
                    color: {name};
                    font-family: 'Consolas', 'Courier New', monospace;
                    font-size: 13px;
                    border: none;
                    padding: 10px;
                }}
            """)
            prompt_label.setStyleSheet(f"color: {name}; font-weight: bold; font-size: 14px; background: transparent;")
            cmd_input.setStyleSheet(f"""
                QLineEdit {{
                    background-color: rgba(30, 30, 30, 220);
                    color: {name};
                    font-family: 'Consolas', 'Courier New', monospace;
                    padding: 8px;
                    font-size: 13px;
                    border: 1px solid rgba(255, 255, 255, 30);
                    border-radius: 6px;
                }}
            """)

        apply_terminal_color(terminal_color)
        color_button = QPushButton("Text Color")
        color_button.setStyleSheet(f"background-color: {theme_color}; color: white; padding: 8px 18px; font-weight: bold; border-radius: 6px;")

        def choose_terminal_color():
            """Pick a terminal text color with a dialog and persist the choice."""
            nonlocal terminal_color
            color = QColorDialog.getColor(terminal_color, self, "Terminal Text Color")
            if color.isValid():
                terminal_color = color
                apply_terminal_color(color)
                config["_terminal_text_color"] = color.name()
                self.shell.save_config_file()

        color_button.clicked.connect(choose_terminal_color)
        color_row = QHBoxLayout()
        color_row.addWidget(color_button)
        color_row.addStretch()
        terminal_layout.addLayout(color_row)

        run_btn = QPushButton("Run")
        run_btn.setStyleSheet(f"background-color: {theme_color}; color: white; padding: 8px 18px; font-weight: bold; border-radius: 6px;")
        new_terminal_btn = QPushButton("New Terminal")
        new_terminal_btn.setStyleSheet(f"background-color: {theme_color}; color: white; padding: 8px 18px; font-weight: bold; border-radius: 6px;")

        input_row.addWidget(prompt_label)
        input_row.addWidget(cmd_input)
        input_row.addWidget(run_btn)
        input_row.addWidget(new_terminal_btn)
        terminal_layout.addLayout(input_row)

        active_command = {"process": None, "resetting": False}

        def stop_command(process):
            """Kill the running terminal command's whole process group.

            Commands run in their own session, so the group kill stops any
            child processes they spawned as well.
            """
            if not process.processId():
                process.kill()
                return
            try:
                os.killpg(process.processId(), signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError as error:
                active_command["resetting"] = False
                message = f"Could not stop the previous command: {error}"
                terminal_view.append(message)
                debug_logging.error(message)

        def new_terminal():
            """Reset the terminal view and history, stopping any running command."""
            cmd_input.clear()
            cmd_input.reset_history_navigation()
            terminal_view.setPlainText(terminal_welcome)
            process = active_command["process"]
            if process is not None:
                active_command["resetting"] = True
                if process.state() == QProcess.ProcessState.Running:
                    stop_command(process)
            cmd_input.setFocus()

        def close_terminal():
            """Silently terminate any running command when the terminal is destroyed."""
            process = active_command["process"]
            if process is not None:
                process.blockSignals(True)
                stop_command(process)
                if process.state() != QProcess.ProcessState.NotRunning and not process.waitForFinished(1000):
                    debug_logging.error("Could not stop the terminal command while closing the logging page.")

        terminal_container.destroyed.connect(close_terminal)

        def execute_command():
            """Run the entered command in /bin/sh and stream its output.

            Starts the command in its own session with a 15-second timeout,
            merging stdout/stderr into the terminal view and recording the
            result in the shell's diagnostic log.
            """
            cmd = cmd_input.text().strip()
            if not cmd or active_command["process"] is not None:
                return
            cmd_input.remember_command(cmd)
            terminal_view.append(f"❯ {cmd}")
            cmd_input.clear()
            process = QProcess(terminal_container)
            parameters = QProcess.UnixProcessParameters()
            parameters.flags = QProcess.UnixProcessFlag.CreateNewSession
            process.setUnixProcessParameters(parameters)
            process.setProgram("/bin/sh")
            process.setArguments(["-c", cmd])
            process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
            active_command["process"] = process
            active_command["resetting"] = False
            run_btn.setEnabled(False)

            captured_output = ""
            displayed_output_chars = {"value": 0}
            output_truncated = {"value": False}
            timed_out = {"value": False}
            handled = {"value": False}
            timeout_timer = QTimer(process)
            timeout_timer.setSingleShot(True)

            def read_output():
                """Append any new command output to the terminal view."""
                nonlocal captured_output
                text = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
                if text and not active_command["resetting"]:
                    capture_remaining = max(0, 300 - len(captured_output))
                    if capture_remaining:
                        captured_output += text[:capture_remaining]

                    display_remaining = max(
                        0,
                        MAX_TERMINAL_COMMAND_OUTPUT_CHARS - displayed_output_chars["value"],
                    )
                    if display_remaining:
                        displayed = text[:display_remaining]
                        terminal_view.append(displayed.rstrip())
                        displayed_output_chars["value"] += len(displayed)
                    if len(text) > display_remaining and not output_truncated["value"]:
                        terminal_view.append("[Command output truncated after 64 KiB.]")
                        output_truncated["value"] = True

            def finish_command(exit_code=None, error_message=None):
                """Finalize the command once: drain output, report errors or timeout.

                Guarded against double invocation from the finished and
                errorOccurred signals; re-enables Run and cleans up the process.
                """
                if handled["value"]:
                    return
                handled["value"] = True
                timeout_timer.stop()
                read_output()
                resetting = active_command["resetting"]
                active_command["process"] = None
                active_command["resetting"] = False
                run_btn.setEnabled(True)

                if resetting:
                    process.deleteLater()
                    return
                if error_message:
                    err_msg = f"Execution error: {error_message}"
                    terminal_view.append(err_msg)
                    debug_logging.error(err_msg)
                elif timed_out["value"]:
                    err_msg = "Execution error: command timed out after 15 seconds"
                    terminal_view.append(err_msg)
                    debug_logging.error(err_msg)
                else:
                    output = captured_output.strip()
                    if not output:
                        terminal_view.append("[Command executed successfully with no output]")
                    debug_logging.info(f"Terminal Command (exit {exit_code}): {cmd}", details=output[:300])
                process.deleteLater()

            process.started.connect(
                lambda: stop_command(process) if active_command["resetting"] else None
            )
            process.readyReadStandardOutput.connect(read_output)
            process.finished.connect(lambda exit_code, _status: finish_command(exit_code))
            process.errorOccurred.connect(
                lambda error: finish_command(error_message=process.errorString())
                if error == QProcess.ProcessError.FailedToStart else None
            )
            timeout_timer.timeout.connect(lambda: (timed_out.__setitem__("value", True), stop_command(process)))
            timeout_timer.start(15000)
            process.start()

        run_btn.clicked.connect(execute_command)
        cmd_input.returnPressed.connect(execute_command)
        new_terminal_btn.clicked.connect(new_terminal)

        self.log_main_tabs.addTab(terminal_container, "Terminal")

        # --- SUB-PAGE 2: Application Logging (Added Second) ---
        app_log_container = QWidget()
        app_log_layout = QVBoxLayout(app_log_container)
        app_log_layout.setContentsMargins(15, 15, 15, 15)
        app_log_layout.setSpacing(12)

        self.level_tabs = QTabWidget()
        self.level_tabs.setStyleSheet(tab_widget_stylesheet(theme_color))

        self.log_views = {}
        levels = [
            ("Critical", "🔴 Critical", "#FF4466"),
            ("Error", "❌ Error", "#FF6666"),
            ("Warning", "⚠️ Warning", "#FFCC00"),
            ("Information", "ℹ️ Information", "#00E5FF"),
            ("Debug", "🐞 Debug", "#BB86FC")
        ]

        for level_key, level_label, color_code in levels:
            view = ApplicationLogView(level_key)
            view.setReadOnly(True)
            view.setStyleSheet(f"""
                QTextEdit {{
                    background-color: rgba(10, 10, 10, 245);
                    color: {color_code};
                    font-family: 'Consolas', 'Courier New', monospace;
                    font-size: 13px;
                    border: none;
                    padding: 10px;
                }}
            """)
            self.log_views[level_key] = view
            self.level_tabs.addTab(view, level_label)
            self.log_entry_received.connect(view.append_log_entry, Qt.ConnectionType.QueuedConnection)

        app_log_layout.addWidget(self.level_tabs)

        action_layout = QHBoxLayout()
        clear_btn = QPushButton("Clear Current Category")
        clear_btn.setStyleSheet("background-color: rgba(60, 60, 60, 200); color: white; padding: 8px 16px; border-radius: 6px; font-weight: bold;")

        clear_all_btn = QPushButton("Clear All Logs")
        clear_all_btn.setStyleSheet("background-color: rgba(70, 30, 30, 200); color: #FFAAAA; padding: 8px 16px; border-radius: 6px; font-weight: bold;")

        refresh_btn = QPushButton("↻ Refresh")
        refresh_btn.setStyleSheet("background-color: rgba(60, 60, 60, 200); color: white; padding: 8px 16px; border-radius: 6px; font-weight: bold;")

        open_file_btn = QPushButton("Open Log File")
        open_file_btn.setStyleSheet(f"background-color: {theme_color}; color: white; padding: 8px 16px; border-radius: 6px; font-weight: bold;")

        action_layout.addWidget(clear_btn)
        action_layout.addWidget(clear_all_btn)
        action_layout.addWidget(refresh_btn)
        action_layout.addStretch()
        action_layout.addWidget(open_file_btn)
        app_log_layout.addLayout(action_layout)

        def reload_logs():
            """Repopulate every level view from the stored shell diagnostic logs."""
            for lvl_key, view in self.log_views.items():
                entries = debug_logging.get_logs(lvl_key)
                lines = []
                for e in entries:
                    detail_str = f"\n       ↳ {e['details']}" if e.get('details') else ""
                    lines.append(f"[{e['timestamp']}] {e['message']}{detail_str}")
                view.setPlainText("\n".join(lines) if lines else f"No {lvl_key} logs recorded.")
                view.verticalScrollBar().setValue(view.verticalScrollBar().maximum())

        def clear_current():
            """Clear the log entries for the level tab currently shown."""
            current_idx = self.level_tabs.currentIndex()
            current_level = levels[current_idx][0]
            debug_logging.clear(current_level)
            reload_logs()

        def clear_all():
            """Clear every log level after user confirmation."""
            if QMessageBox.question(self, "Clear Logs", "Are you sure you want to clear all logs?") == QMessageBox.StandardButton.Yes:
                debug_logging.clear()
                reload_logs()

        def open_file():
            """Open the shell log file with the platform's default viewer."""
            import subprocess, os, sys
            if LOG_FILE.exists():
                if sys.platform == "win32":
                    os.startfile(str(LOG_FILE))
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", str(LOG_FILE)])
                else:
                    subprocess.Popen(["xdg-open", str(LOG_FILE)])
            else:
                QMessageBox.information(self, "Log File", "Log file does not exist yet.")

        clear_btn.clicked.connect(clear_current)
        clear_all_btn.clicked.connect(clear_all)
        refresh_btn.clicked.connect(reload_logs)
        open_file_btn.clicked.connect(open_file)

        listener = self.log_entry_received.emit
        debug_logging.add_listener(listener)
        remove_listener = debug_logging.remove_listener
        app_log_container.destroyed.connect(lambda: remove_listener(listener))
        reload_logs()

        self.log_main_tabs.addTab(app_log_container, "Application Logs")

        # --- SUB-PAGE 3: Operating System Logs ---
        system_log_container = QWidget()
        system_log_layout = QVBoxLayout(system_log_container)
        system_log_layout.setContentsMargins(15, 15, 15, 15)
        system_log_layout.setSpacing(12)

        system_log_tabs = QTabWidget()
        system_log_tabs.setStyleSheet(self.level_tabs.styleSheet())
        system_log_views = {}
        system_log_levels = [
            ("Critical", "#FF4466"),
            ("Error", "#FF6666"),
            ("Warning", "#FFCC00"),
            ("Information", "#00E5FF")
        ]
        for level_name, color_code in system_log_levels:
            view = QTextEdit()
            view.setReadOnly(True)
            view.document().setMaximumBlockCount(MAX_LOG_VIEW_BLOCKS)
            view.setStyleSheet(f"""
                QTextEdit {{
                    background-color: rgba(10, 10, 10, 245);
                    color: {color_code};
                    font-family: 'Consolas', 'Courier New', monospace;
                    font-size: 13px;
                    border: none;
                    padding: 10px;
                }}
            """)
            system_log_views[level_name] = view
            system_log_tabs.addTab(view, level_name)

        system_log_layout.addWidget(system_log_tabs)
        system_log_status = QLabel("Showing the latest 1000 system journal entries.")
        system_log_status.setStyleSheet("color: #888888; font-size: 13px;")
        system_log_layout.addWidget(system_log_status)

        refresh_system_logs_button = QPushButton("Refresh System Logs")
        refresh_system_logs_button.setStyleSheet(f"background-color: {theme_color}; color: white; padding: 8px 16px; font-weight: bold; border-radius: 6px;")
        system_log_layout.addWidget(refresh_system_logs_button, alignment=Qt.AlignmentFlag.AlignLeft)

        system_log_process = QProcess(system_log_container)
        system_log_process.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        system_log_output = bytearray()
        system_log_error = bytearray()
        system_log_request_finished = {"value": False}

        def read_system_log_output():
            """Buffer journalctl stdout as it arrives."""
            system_log_output.extend(bytes(system_log_process.readAllStandardOutput()))

        def read_system_log_error():
            """Buffer journalctl stderr as it arrives."""
            system_log_error.extend(bytes(system_log_process.readAllStandardError()))

        def display_system_log_error(message):
            """Show the same error message in every system log level view."""
            for view in system_log_views.values():
                view.setPlainText(message)

        def finish_system_log_refresh(exit_code=None, error_message=None):
            """Parse journalctl JSON output and fill the per-level system log views.

            Runs once per refresh; maps journal priorities onto Critical,
            Error, Warning, and Information tabs, formatting each entry with
            a local timestamp and its source unit. Errors are surfaced with a
            permissions hint when relevant.
            """
            if system_log_request_finished["value"]:
                return
            system_log_request_finished["value"] = True
            read_system_log_output()
            read_system_log_error()
            refresh_system_logs_button.setEnabled(True)

            if error_message or exit_code != 0:
                details = bytes(system_log_error).decode("utf-8", errors="replace").strip()
                message = error_message or details or f"journalctl exited with status {exit_code}."
                if "permission denied" in message.lower() or "not seeing messages" in message.lower():
                    message += "\nAccess to system-wide logs may require systemd-journal group permissions."
                display_system_log_error(message)
                system_log_status.setText("Unable to read system logs.")
                return

            filtered_entries = {level_name: [] for level_name, _ in system_log_levels}
            for line in bytes(system_log_output).splitlines():
                try:
                    entry = json.loads(line)
                    priority = int(entry.get("PRIORITY", -1))
                except (json.JSONDecodeError, TypeError, ValueError):
                    continue

                if priority <= 2:
                    level_name = "Critical"
                elif priority == 3:
                    level_name = "Error"
                elif priority == 4:
                    level_name = "Warning"
                elif priority in (5, 6):
                    level_name = "Information"
                else:
                    continue

                try:
                    timestamp = datetime.fromtimestamp(
                        int(entry.get("__REALTIME_TIMESTAMP", "0")) / 1_000_000,
                        tz=timezone.utc
                    ).astimezone().strftime("%Y-%m-%d %H:%M:%S")
                except (TypeError, ValueError, OSError):
                    timestamp = "Unknown time"
                source = entry.get("_SYSTEMD_UNIT") or entry.get("SYSLOG_IDENTIFIER") or entry.get("_COMM", "system")
                message = str(entry.get("MESSAGE", ""))
                filtered_entries[level_name].append(f"[{timestamp}] [{source}] {message}")

            for level_name, view in system_log_views.items():
                lines = filtered_entries[level_name]
                view.setPlainText("\n".join(lines) if lines else f"No {level_name.lower()} system logs found.")
                view.verticalScrollBar().setValue(view.verticalScrollBar().maximum())
            system_log_status.setText("Showing the latest 1000 system journal entries.")

        def refresh_system_logs():
            """Start a journalctl query for the latest 1000 entries if idle."""
            if system_log_process.state() != QProcess.ProcessState.NotRunning:
                return
            system_log_output.clear()
            system_log_error.clear()
            system_log_request_finished["value"] = False
            refresh_system_logs_button.setEnabled(False)
            system_log_status.setText("Loading system logs...")
            for view in system_log_views.values():
                view.setPlainText("Loading system logs...")
            system_log_process.setProgram("journalctl")
            system_log_process.setArguments(["--no-pager", "--output=json", "-n", "1000"])
            system_log_process.start()

        system_log_process.readyReadStandardOutput.connect(read_system_log_output)
        system_log_process.readyReadStandardError.connect(read_system_log_error)
        system_log_process.finished.connect(
            lambda exit_code, _status: finish_system_log_refresh(exit_code)
        )
        system_log_process.errorOccurred.connect(
            lambda error: finish_system_log_refresh(error_message=system_log_process.errorString())
            if error == QProcess.ProcessError.FailedToStart else None
        )
        refresh_system_logs_button.clicked.connect(refresh_system_logs)
        system_log_timer = QTimer(system_log_container)
        system_log_timer.timeout.connect(refresh_system_logs)
        system_log_timer.start(15000)

        def close_system_logs():
            """Stop the refresh timer and any running journalctl query on teardown."""
            system_log_timer.stop()
            system_log_process.blockSignals(True)
            if system_log_process.state() != QProcess.ProcessState.NotRunning:
                system_log_process.kill()
                if not system_log_process.waitForFinished(1000):
                    debug_logging.error("Could not stop the system log refresh while closing the logging page.")

        system_log_container.destroyed.connect(close_system_logs)
        refresh_system_logs()

        self.log_main_tabs.addTab(system_log_container, "System Logs")

        layout.addWidget(self.log_main_tabs)
        return card
