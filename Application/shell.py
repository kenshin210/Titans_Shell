# -*- coding: utf-8 -*-
import os
import sys
import subprocess
import time
import shutil
import fcntl

_startup_screen = None
if __name__ == "__main__":
    from Application.startup import start_startup_screen
    _startup_screen = start_startup_screen()

from pathlib import Path
from PyQt6.QtWidgets import (
    QApplication, QWidget, QHBoxLayout, QPushButton, QVBoxLayout, QLabel,
    QDialog, QMessageBox, QToolButton, QMenu,
    QStackedWidget, QTabWidget
)
from PyQt6.QtCore import (
    Qt, QTimer, pyqtSignal
)
from PyQt6 import sip
from PyQt6.QtGui import (
    QIcon, QAction, QColor, QFont, QPalette, QKeySequence, QShortcut,
)
from .styles import load_stylesheet

from Application.ui.Settings.DebugLogging import (
    install_excepthook,
    log_critical,
    log_error,
    log_info,
    log_warning,
)

install_excepthook()

from .core.config import (
    DEFAULT_CONFIG,
    DEFAULT_CONTROLLER_BINDINGS,
    load_config,
    save_config,
)
from .core.session_manager import SessionManager
from .core.app_launcher import AppLauncher
from .core.application_manager import ApplicationManager
from .core.window_activation import WindowActivationManager
from .core.controller import (
    PYGAME_AVAILABLE,
    PygameControllerThread,
    load_controller_bindings,
    map_raw_input,
)
from .core.global_shortcut import GlobalShortcutListener
from .core.browser_controller import (
    is_wayland_session,
)
from .core.sound import NavigationSoundPlayer
from .core.time_sync import fetch_ntp_time
from .core.github_update import GitHubUpdateService
from .core import controller_inputs, modules, overlay_button, performance
from .core.notification_monitor import setup_notification_monitor
from .core.notification_system import NotificationCategory, NotificationPreferences, notify
from .ui.InstallApps import AppsHubWidget
from .ui.Settings.tab_style import tab_widget_stylesheet
from .ui.Settings.AsyncTask import TaskRunnerMixin, cleanup_all_tasks
from .ui.controller_router import ControllerRouter
from .ui.dialogs.app_editor import ApplicationEditorDialog
from .ui.dialogs.themed_message_box import ThemedMessageBox
from .ui.integrations import Integrations
from .ui.dialogs.password_keyboard import PasswordKeyboard
from .ui.keyboard_manager import KeyboardManager
from .ui.power_menu import PowerMenu
from .ui.transitions import PageTransitions
from .ui.widgets.animated_button import AnimatedShellButton
from .ui.widgets.battery_indicator import BatteryIndicator
from .ui.widgets import home_layouts
from .ui.widgets.home_info import HomeInfo
from .ui.widgets.video_background import VideoBackground
from .ui.widgets.wifi_indicator import WiFiIndicator
from .ui.widgets.app_switcher import AppSwitcherWidget
from .core.privilege_manager import get_privilege_manager
from .core.home_profiles import CAROUSEL, GRID, ROW, home_application_pages, home_layout, normalize_home_profiles
from .core.user_manager import current_user_display_name
from .core import button_style, corner_style
from .core.accessibility import text_scale_percent
from .ui.Settings.module_recovery import build_settings_failure_page
from .ui.Settings.controller_focus import SettingsFocusOverlay
from .ui.widgets.control_centre_overlay import ControlCentreOverlay
from .ui.widgets.quick_settings_overlay import QuickSettingsOverlay
from .ui.widgets.screensaver import Screensaver

# One press of a button can arrive in two ways; it must not open the menu twice.
CONTROL_CENTRE_REPEAT_SECONDS = 0.3


class MainApp(QWidget, TaskRunnerMixin):
    app_finished_signal = pyqtSignal()
    startup_ready = pyqtSignal()

    def __init__(self):
        """Build the Titans Shell window: load the configuration, create the
        application/session/privilege managers, build the UI, register global
        shortcuts and start the controller polling thread when available.
        """
        super().__init__()
        log_info("Starting Titans HTPC Shell...")
        self.config = load_config()
        self._home_page_index = 0
        self._tile_focus_waiting = False
        self.transitions = PageTransitions(self)
        self.app_manager = ApplicationManager()
        self._shell_update_service = GitHubUpdateService(self)
        self._shell_update_service.installed.connect(self.offer_restart_after_update)
        self._shell_update_service.packages_needed.connect(self.offer_packages_after_update)
        self._shell_update_service.packages_finished.connect(self.on_packages_finished)
        self._shell_update_restart_pending = False
        self._update_packages_pending = False
        self._update_prompt_open = False
        self._restart_requested = False
        self._base_application_font = QApplication.font()
        self._base_application_palette = QApplication.palette()
        self.controller_capture_active = False
        self.active_app_process = None
        self.active_app_id = None
        self.active_app_controller_close_enabled = False
        self.active_app_is_firefox = False
        self.controllers_released = False
        self.app_launcher = AppLauncher(self)
        self.controller_router = ControllerRouter(self)
        self.browser_controller = None
        self.browser_controller_error = None
        self.shortcut_keyboard = None
        self.shortcut_keyboard_error = None
        self.shell_sleeping = False
        self._controller_enabled = PYGAME_AVAILABLE and modules.is_active(self.config, "controller")
        self._startup_controller_ready = not self._controller_enabled
        self.reload_controller_profile()
        self.video_background = VideoBackground(self)
        self.home_info = HomeInfo(self)
        self.power_actions = PowerMenu(self)
        self.integrations = Integrations(self)
        self.keyboard_manager = KeyboardManager(self)
        self.connect_app_launcher()

        # Role checks and the audit log of administrator jobs
        self.privilege_manager = get_privilege_manager()

        self.app_finished_signal.connect(self.app_launcher.on_app_finished)

        self.nav_sound = NavigationSoundPlayer(self.config)
        self.apply_button_style()
        corner_style.set_corner_style(self.config.get("_corner_style", corner_style.ROUNDED))
        self.initUI()
        self.screensaver = Screensaver(self)
        self._control_centre_shortcut = QShortcut(
            QKeySequence(self.config.get("_control_centre_shortcut", "Ctrl+Shift+Space")),
            self,
        )
        self._control_centre_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._control_centre_shortcut.activated.connect(self.show_control_centre)
        self.keyboard_manager.setup_on_screen_keyboard_shortcut()
        self.global_shortcut_listener = GlobalShortcutListener(
            self.config.get("_control_centre_shortcut", "Ctrl+Shift+Space"),
            self,
        )
        self.global_shortcut_listener.shortcut_activated.connect(
            self.show_control_centre_from_global_shortcut
        )
        if modules.is_active(self.config, "global_shortcuts"):
            self.global_shortcut_listener.start()
        self.apply_accessibility_settings()
        self.session_manager = SessionManager()
        self.session_manager.update_heartbeat()
        self.session_heartbeat_timer = QTimer(self)
        self.session_heartbeat_timer.timeout.connect(self.session_manager.update_heartbeat)
        self.session_heartbeat_timer.start(1000)
        QApplication.instance().focusChanged.connect(self.on_focus_changed)
        self.home_info.start_ntp_sync_thread()
        self.integrations.setup_kde_connect()
        self.keyboard_manager.setup_password_windows()
        self._announced_overlay_conflict = None
        self.overlay_button_listener = None
        self.setup_overlay_button()
        setup_notification_monitor(self)
        if self.config.get("_performance_visible", False):
            performance.display_for(self).apply()

        if self._controller_enabled:
            self.controller_thread = PygameControllerThread(self)
            self.controller_thread.initialized.connect(self.controller_initialized)
            self.controller_thread.controller_input.connect(self.controller_router.handle_mapped_controller_input)
            self.controller_thread.button_pressed.connect(self.controller_router.handle_controller_button_pressed)
            self.controller_thread.button_released.connect(self.controller_router.handle_controller_button_released)
            self.controller_thread.controller_removed.connect(self.controller_router.handle_controller_removed)
            self.controller_thread.controllers_reset.connect(self.controller_router.cancel_controller_back_hold)
            self.controller_thread.axis_repeat.connect(self.controller_router.handle_controller_axis_repeat)
            self.controller_thread.keyboard_shortcut.connect(self.keyboard_manager.reopen_shortcut_keyboard)
            self.controller_thread.browser_pointer.connect(self.handle_browser_pointer)
            self.controller_thread.browser_pointer_error.connect(self.handle_browser_pointer_error)
            self.controller_router.apply_settings()
            self.controller_thread.start()

    def controller_initialized(self):
        """Mark controller startup as complete and signal that the shell is ready."""
        self._startup_controller_ready = True
        self.startup_ready.emit()

    def reload_controller_profile(self):
        """Reload controller button/axis bindings from the configured profile."""
        profile_name = self.config.get("_controller_profile", "Xbox Controller.json")
        self.controller_bindings = load_controller_bindings(profile_name)
        self.controller_router.apply_settings()
        if getattr(self, "overlay_button_listener", None) is not None:
            self.overlay_button_listener.configure(bindings=self.controller_bindings)

    def setup_overlay_button(self):
        """Start or stop watching for the Control Centre controller button."""
        listener = self.overlay_button_listener
        wanted = (
            modules.is_active(self.config, "control_centre")
            and modules.is_active(self.config, "control_centre_button")
        )
        if not wanted:
            if listener is not None:
                listener.stop()
                listener.wait(3000)
                listener.deleteLater()
                self.overlay_button_listener = None
            return
        if listener is None:
            listener = overlay_button.OverlayButtonListener(self)
            listener.activated.connect(self.on_overlay_button)
            listener.conflict_changed.connect(self.on_overlay_button_conflict)
            listener.captured_input.connect(self.on_captured_overlay_input)
            self.overlay_button_listener = listener
        listener.configure(
            mode=self.config.get("_control_centre_button", overlay_button.AUTOMATIC),
            bindings=self.controller_bindings,
            app_reason=self.overlay_button_app_reason(),
        )
        if not listener.isRunning():
            listener.start()

    def overlay_button_app_reason(self):
        """Return why the running app needs the Xbox button if the profile closes apps with it, or ''."""
        if self.active_app_process is not None and self.active_app_controller_close_enabled:
            return "the Xbox button closes the app that is open"
        return ""

    def on_overlay_button(self):
        """Open the Control Centre from the controller, in place of one that is open already."""
        overlay = getattr(self, "control_centre_overlay", None)
        if overlay is not None and overlay.isVisible():
            if QApplication.activeModalWidget() in (None, overlay):
                self.show_control_centre()
            return
        if self.controller_router.capturing() or self.shortcut_keyboard is not None or self.shortcut_keyboard_error is not None:
            return
        if self.screensaver.activity():
            return  # The press only ended the screensaver.
        if QApplication.activeModalWidget() is None:
            self.show_control_centre()

    def on_captured_overlay_input(self, input_name):
        """Move through the Control Centre, or the password keyboard, while the running app does not get the controller."""
        if self.password_keyboard_open():
            self.controller_router.handle_mapped_controller_input(input_name, False)
            return
        overlay = getattr(self, "control_centre_overlay", None)
        action = map_raw_input(input_name, self.controller_bindings)
        if overlay is not None and action == "control_centre":
            self.show_control_centre()
        elif overlay is not None and action:
            overlay.handle_controller_action(action)

    def password_keyboard_open(self):
        """Return whether the keyboard for another program's password window is open."""
        return isinstance(self.shortcut_keyboard, PasswordKeyboard)

    def update_controller_capture(self):
        """Take the controller from an app that reads it itself while Titans shows something over that app."""
        if self.overlay_button_listener is not None:
            over_app = getattr(self, "control_centre_overlay", None) is not None or self.password_keyboard_open()
            self.overlay_button_listener.set_capture(over_app and self.shell_sleeping and self.controllers_released)

    def on_overlay_button_conflict(self, conflict):
        """Tell the user which buttons open the Control Centre when that changes."""
        key = (getattr(self, "active_app_id", None), conflict)
        if not conflict or key == self._announced_overlay_conflict:
            return
        self._announced_overlay_conflict = key
        text = f"Hold View + Menu to open the Control Centre: {conflict}."
        log_info(text)
        try:
            enabled = NotificationPreferences().is_enabled(NotificationCategory.DEVICE.value)
        except ValueError as error:
            log_warning(f"Notification choices could not be read: {error}")
            enabled = True
        if enabled:
            performance.display_for(self).show_message(text)
            notify("Control Centre button changed", text, NotificationCategory.DEVICE)

    def handle_browser_pointer(self, x, y, left_trigger, right_trigger):
        """Forward analogue pointer motion and triggers to the external app cursor while an application is running."""
        if self.shell_sleeping and self.browser_controller:
            if self.config.get(controller_inputs.SWAP_TRIGGERS, False):
                left_trigger, right_trigger = right_trigger, left_trigger
            try:
                self.browser_controller.handle_pointer(
                    x, y, left_trigger, right_trigger,
                    controller_inputs.CURSOR_SPEED.read(self.config),
                )
            except OSError as error:
                self.disable_browser_controller(error)

    def handle_browser_pointer_error(self, message):
        """Remember a pointer failure so it can be reported when the shell wakes up."""
        if self.shell_sleeping and self.browser_controller:
            self.browser_controller_error = f"External app cursor unavailable: {message}"

    def disable_browser_controller(self, error):
        """Shut down external app controller input after a failure and report it."""
        log_error(f"External app controller input failed: {error}")
        self.browser_controller_error = str(error)
        controller_thread = getattr(self, "controller_thread", None)
        if controller_thread is not None:
            controller_thread.set_browser_pointer_enabled(False)
        if self.browser_controller is not None:
            self.browser_controller.close()
            self.browser_controller = None
        if is_wayland_session():
            self.keyboard_manager.show_wayland_virtual_input_error(str(error))

    def applications_module_enabled(self):
        """Report whether the optional Applications module is enabled in the configuration."""
        return modules.is_active(self.config, "applications")

    def apply_applications_module(self):
        """Show the Home / Applications tabs only while the Applications module is enabled."""
        enabled = self.applications_module_enabled()
        self.home_tabs.setTabVisible(1, enabled)
        self.home_tabs.tabBar().setVisible(enabled)
        if not enabled:
            self.home_tabs.setCurrentIndex(0)

    def save_config_file(self):
        """Persist the current configuration to disk."""
        save_config(self.config)

    def on_focus_changed(self, old_widget, new_widget):
        """Play the navigation sound when focus genuinely moves between buttons while the shell is visible."""
        # Skip the initial focus grab so the sound only marks real movement.
        if old_widget is None or new_widget is None:
            return
        if self.shell_sleeping or self.isHidden():
            return
        if isinstance(new_widget, (QPushButton, QToolButton)):
            self.nav_sound.play()

    def refresh_battery_indicator(self):
        """Reload the battery indicator if it has been created."""
        if hasattr(self, "battery_indicator"):
            self.battery_indicator.reload()

    def apply_module(self, key):
        """Apply a module switched on or off in Settings > Modules to the running shell."""
        if key == "background_video":
            self.init_video_background()
        elif key == "weather":
            self.weather_label.setVisible(modules.is_active(self.config, "weather"))
            self.home_info.refresh_weather()
        elif key == "titans_cast":
            self.integrations.setup_titans_cast()
        elif key == "kde_connect":
            self.integrations.setup_kde_connect()
        elif key == "on_screen_keyboard":
            self.keyboard_manager.setup_password_windows()
        elif key in ("control_centre", "control_centre_button"):
            self.setup_overlay_button()
            self.update_control_centre_button()
        elif key in ("performance", "fps_counter"):
            performance.display_for(self).apply()
        elif key == "notifications":
            setup_notification_monitor(self)
        elif key == "battery":
            self.apply_battery_module()
        elif key == "clock":
            self.clock_label.setVisible(modules.is_active(self.config, "clock"))
        elif key == "update_checks":
            self._shell_update_service.set_automatic(modules.is_active(self.config, "update_checks"))
        elif key == "screensaver":
            screensaver = getattr(self, "screensaver", None)
            if screensaver is not None and not modules.is_active(self.config, "screensaver"):
                screensaver.stop()
        elif key == "applications":
            self.apply_applications_module()
        elif key == "time_sync":
            if modules.is_active(self.config, "time_sync"):
                self.home_info.start_ntp_sync_thread()
            else:
                self.home_info.stop_ntp_sync_thread()

    def apply_battery_module(self):
        """Show the controller battery only while its module is on."""
        self.battery_indicator.set_enabled(modules.is_active(self.config, "battery"))

    def update_control_centre_button(self):
        """Show the Home button of the Control Centre when it is chosen and the module is on."""
        if hasattr(self, "control_centre_btn"):
            self.control_centre_btn.setVisible(
                self.config.get("_show_control_centre_button", False)
                and modules.is_active(self.config, "control_centre")
            )

    def reopen_settings_section(self, section):
        """Rebuild the open settings menu on the given section."""
        widget = getattr(self, "current_settings_widget", None)
        advanced = type(widget).__name__ == "AdvancedSettingsWidget"
        self._pending_settings_section = section
        if self.build_settings_view(advanced) and hasattr(self.current_settings_widget, "focus_current_menu_item"):
            self.current_settings_widget.focus_current_menu_item()
            # Pages can hand focus back to the control the user was on.
            from Application.ui.Settings.ModulesSettings import ModulesSettingsWidget
            for page in self.current_settings_widget.findChildren(ModulesSettingsWidget):
                QTimer.singleShot(0, page.restore_focus)

    def update_home_version(self):
        """Refresh the version label from the shell update service."""
        version = self._shell_update_service.current_version or "Unavailable"
        self.version_label.setText(f"Version: {version}")

    def initUI(self):
        """Build the entire shell interface: video background, home page with tabs,
        application tiles, power menu, settings page and the clock/weather timers.
        """
        self.setWindowTitle("Application Shell")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.showFullScreen()

        self.bg_label = QLabel(self)
        self.bg_label.setObjectName("shellBackground")
        self.bg_label.setGeometry(self.rect())
        self.bg_label.setScaledContents(True)
        self.bg_label.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.bg_label.setStyleSheet(load_stylesheet())
        self.bg_label.show()

        self.init_video_background()

        self.content_widget = QWidget(self)
        self.content_widget.setObjectName("contentWidget")
        self.content_widget.setGeometry(self.rect())
        self.video_background.update_content_background()
        self.content_widget.show()

        root_layout = QVBoxLayout(self.content_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)

        self.stacked_widget = QStackedWidget(self.content_widget)
        root_layout.addWidget(self.stacked_widget)

        self.build_home_page()

        # ================= PAGE 1: INTEGRATED SETTINGS PAGE =================
        self.settings_page = QWidget()
        self.settings_page.setObjectName("settingsPage")
        self.settings_page.setStyleSheet(load_stylesheet())
        self.settings_page_layout = QVBoxLayout(self.settings_page)
        self.settings_page_layout.setContentsMargins(40, 30, 40, 30)

        self.settings_container = QVBoxLayout()
        self.settings_container.setContentsMargins(0, 0, 0, 0)
        self.settings_page_layout.addLayout(self.settings_container)

        self.stacked_widget.addWidget(self.home_page)
        self.stacked_widget.addWidget(self.settings_page)
        self.home_focus_overlay = SettingsFocusOverlay(self, scope=self.home_tab)
        QTimer.singleShot(0, self.focus_waiting_tile)  # The page is shown when the event loop starts.

        self.content_widget.raise_()

        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.home_info.update_clock_display)
        self.clock_timer.start(1000)
        self.home_info.update_clock_display()

        self.weather_timer = QTimer(self)
        self.weather_timer.timeout.connect(self.home_info.refresh_weather)
        self.weather_timer.start(30 * 60 * 1000)
        self.home_info.refresh_weather()

    def build_home_page(self):
        """Build the Home page: its tabs, the top bar, the application tiles and the bottom bar."""
        self.home_page = QWidget()
        self.home_page.setObjectName("homePage")
        self.home_page.setStyleSheet(load_stylesheet())
        home_page_layout = QVBoxLayout(self.home_page)
        home_page_layout.setContentsMargins(0, 0, 0, 0)

        # "Home" keeps the original shell view; "Applications" browses the pacman repositories.
        self.home_tabs = QTabWidget()
        self.home_tabs.setObjectName("homeTabs")
        self.home_tabs.setStyleSheet(
            tab_widget_stylesheet(self.get_theme_color())
            + "QTabWidget#homeTabs::pane { background: transparent; border: none; }"
            + "QTabWidget#homeTabs::tab-bar { alignment: center; }"
        )
        self.home_tab = QWidget()
        self.home_tab.setObjectName("homeTab")
        self.home_tab.setStyleSheet(load_stylesheet())
        self.home_tabs.addTab(self.home_tab, "Home")
        self.install_apps_widget = AppsHubWidget(self)
        self.home_tabs.addTab(self.install_apps_widget, "Applications")
        self.app_switcher_widget = AppSwitcherWidget(self, app_manager=self.app_manager)
        self.app_switcher_widget.app_selected.connect(self.app_launcher.activate_managed_app)
        self.app_launcher.ended.connect(self.app_switcher_widget.update_app_display)
        self.home_tabs.addTab(self.app_switcher_widget, "Running Apps")
        home_page_layout.addWidget(self.home_tabs)
        self.apply_applications_module()
        self.home_tabs.currentChanged.connect(self.transitions.animate_home_transition)
        self.home_tabs.currentChanged.connect(self.focus_waiting_tile)

        self.main_layout = QVBoxLayout(self.home_tab)
        self.main_layout.setContentsMargins(40, 40, 40, 40)

        top_layout = QHBoxLayout()
        self.user_profile_label = QLabel(current_user_display_name())
        self.user_profile_label.setObjectName("shellUserProfile")
        self.user_profile_label.setStyleSheet(
            "background: transparent; color: #FFFFFF; font-size: 15px; font-weight: bold;"
        )
        top_layout.addWidget(self.user_profile_label, alignment=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        top_layout.addStretch()

        self.build_power_menu()
        self.battery_indicator = BatteryIndicator(self.config, self)
        self.apply_battery_module()
        top_layout.addWidget(self.battery_indicator, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        
        # Add WiFi indicator between battery and power button
        self.wifi_indicator = WiFiIndicator(self.config, self)
        top_layout.addWidget(self.wifi_indicator, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        
        top_layout.addSpacing(15)
        top_layout.addWidget(self.power_btn, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)

        self.main_layout.addLayout(top_layout)

        self.title_label = QLabel("Choose Application:")
        self.title_label.setObjectName("shellTitle")
        self.title_label.setStyleSheet(load_stylesheet())
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.main_layout.addWidget(self.title_label)

        self.main_layout.addStretch()

        bottom_layout = self.build_bottom_bar()

        self.apps_container = QWidget()
        self.apps_layout_kind = home_layout(self.config)
        self.apps_layout = home_layouts.replace_layout(self.apps_container, self.apps_layout_kind)
        self.main_layout.addWidget(self.apps_container)
        self.home_page_label = QLabel()
        self.home_page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.home_page_label.setStyleSheet("color: #AAAAAA; background: transparent;")
        self.main_layout.addWidget(self.home_page_label)

        self.refresh_applications_view()

        self.main_layout.addStretch()
        self.main_layout.addLayout(bottom_layout)

    def build_power_menu(self):
        """Build the power button and its menu."""
        self.power_btn = QToolButton(self)
        self.power_btn.setFixedSize(65, 65)
        self.power_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)

        self.power_menu = QMenu(self)
        self.power_menu.setObjectName("powerMenu")
        self.power_menu.setStyleSheet(load_stylesheet(theme_color=self.get_theme_color()))

        action_exit = QAction("Exit Shell", self)
        action_exit.triggered.connect(self.exit_shell)

        action_sleep = QAction("Sleep", self)
        action_sleep.triggered.connect(self.power_actions.trigger_sleep)

        action_restart = QAction("Restart", self)
        action_restart.triggered.connect(self.power_actions.trigger_restart)

        action_shutdown = QAction("Shutdown", self)
        action_shutdown.triggered.connect(self.power_actions.trigger_shutdown)

        self.power_menu.addAction(action_exit)
        self.power_menu.addAction(action_sleep)
        self.power_menu.addAction(action_restart)
        self.power_menu.addAction(action_shutdown)
        self.power_menu.aboutToShow.connect(
            lambda: self.power_menu.setActiveAction(self.power_menu.actions()[0])
        )

        self.power_btn.setMenu(self.power_menu)
        self.power_actions.update_power_button_display()

    def build_bottom_bar(self):
        """Build the row under the tiles: weather, clock and version on the left, the buttons on the right."""
        bottom_layout = QHBoxLayout()
        bottom_layout.addLayout(self.home_info.create_home_info_layout())

        self.config_btn = QPushButton("⚙ Settings")
        self.config_btn.setObjectName("shellSettingsButton")
        self.update_settings_button_style()
        self.config_btn.clicked.connect(self.show_quick_settings)
        bottom_layout.addStretch()
        self.control_centre_btn = QPushButton("☰ Control Centre")
        self.control_centre_btn.setObjectName("shellSettingsButton")
        self.update_settings_button_style()
        self.control_centre_btn.clicked.connect(self.show_control_centre)
        self.update_control_centre_button()
        bottom_layout.addWidget(
            self.control_centre_btn,
            alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
        )
        bottom_layout.addWidget(self.config_btn, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        return bottom_layout

    def exit_shell(self):
        """Ask for confirmation, then close the shell."""
        theme_color = self.get_theme_color()
        dialog = ThemedMessageBox(
            self,
            title="Exit Shell",
            message="Are you sure you want to exit the shell?",
            theme_color=theme_color
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            log_info("User initiated exit. Stopping background video and closing shell.")
            self.close()

    def show_error_overlay(self, title, message):
        """Show a themed OK-only error dialog."""
        dialog = ThemedMessageBox(
            self,
            title=title,
            message=message,
            theme_color=self.get_theme_color()
        )
        dialog.no_btn.hide()
        dialog.yes_btn.setText("OK")
        dialog.exec()

    def offer_restart_after_update(self):
        """Remember that an installed shell update wants a restart and prompt once the shell is awake."""
        self._shell_update_restart_pending = True
        QTimer.singleShot(0, self.finish_update_prompts)

    def offer_packages_after_update(self):
        """Remember that the installed update needs packages and prompt once the shell is awake."""
        self._update_packages_pending = True
        QTimer.singleShot(0, self.finish_update_prompts)

    def finish_update_prompts(self):
        """Offer what an installed update still needs: first its packages, then a restart."""
        if self._update_prompt_open or self.shell_sleeping or self._shell_update_service.busy:
            return
        self._update_prompt_open = True
        try:
            if self._update_packages_pending:
                self._update_packages_pending = False
                self.prompt_packages_after_update()
            if not self._shell_update_service.busy:
                self.prompt_restart_after_update()
        finally:
            self._update_prompt_open = False

    def prompt_packages_after_update(self):
        """Ask to install the packages the new version needs."""
        report = self._shell_update_service.dependencies
        if report is None or not report.missing:
            return
        answer = QMessageBox.question(
            self, "Install Missing Packages",
            "This version of Titans needs packages that are not installed yet:\n\n"
            f"{', '.join(report.missing)}\n\n"
            "Install them now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._update_packages = report
            self._shell_update_service.install_missing_dependencies()

    def on_packages_finished(self, complete):
        """After missing packages were installed and checked again, continue with the restart."""
        requested, self._update_packages = getattr(self, "_update_packages", None), None
        if requested is None:
            pass  # Installed from the System Update page, which shows the result itself.
        elif not complete:
            service = self._shell_update_service
            self.show_error_overlay(
                "Packages Not Installed",
                f"{service.dependency_message or service.dependencies.summary()}\n\n"
                "Try again in Settings > About Device > System Update.",
            )
        elif requested.python:
            self._shell_update_restart_pending = True
        QTimer.singleShot(0, self.finish_update_prompts)

    def prompt_restart_after_update(self):
        """Ask the user to restart Titans Shell so an installed update takes effect."""
        if not self._shell_update_restart_pending or self.shell_sleeping:
            return
        self._shell_update_restart_pending = False
        answer = QMessageBox.question(
            self, "Restart Titans Shell",
            "The shell update was installed. Restart Titans now to apply it? "
            "Your computer will not reboot.",
        )
        if answer == QMessageBox.StandardButton.Yes and self.close():
            self._restart_requested = True
            QApplication.quit()

    def closeEvent(self, event):
        """Refuse to close while updates, package operations or async tasks are
        still running; otherwise stop listeners, threads and timers and release
        video, credential and input resources before shutdown.
        """
        log_info("Checking async tasks before shell shutdown.")
        shell_update = getattr(self, "_shell_update_service", None)
        if shell_update is not None and getattr(shell_update, "installing", False) is True:
            self.show_error_overlay(
                "Shell Update Still Running",
                "Wait for the shell update to finish before closing Titans.",
            )
            event.ignore()
            return
        system_update = getattr(self, "_system_update", None)
        if system_update is not None and system_update.process is not None:
            self.show_error_overlay(
                "Package Operation Still Running",
                "Wait for the system update or package repair to finish before closing the shell."
            )
            event.ignore()
            return
        jellyfin = getattr(self, "_jellyfin_passthrough", None)
        if jellyfin is not None and jellyfin.changing:
            self.show_error_overlay(
                "Jellyfin Audio Setup Still Running",
                "Wait for the Jellyfin audio changes to finish before closing Titans.",
            )
            event.ignore()
            return
        if not cleanup_all_tasks(timeout_ms=3000):
            self.show_error_overlay(
                "Tasks Still Running",
                "A background task is still running. Wait for it to finish, then close the shell again."
            )
            event.ignore()
            return

        for listener_name in ("global_shortcut_listener", "global_keyboard_shortcut_listener"):
            listener = getattr(self, listener_name, None)
            if listener is not None and listener.isRunning():
                listener.stop()
                if not listener.wait(3000):
                    log_warning(
                        "Global keyboard shortcut listener did not stop within timeout."
                    )
                    self.show_error_overlay(
                        "Keyboard Shortcut Still Stopping",
                        "The global keyboard shortcut is still shutting down. "
                        "Wait a moment, then close the shell again.",
                    )
                    event.ignore()
                    return

        controller_thread = getattr(self, "controller_thread", None)
        if controller_thread is not None and controller_thread.isRunning():
            log_info("Stopping controller polling thread during shell shutdown.")
            controller_thread.stop()
            if not controller_thread.wait(5000):
                log_warning("Controller thread did not stop within timeout; shell shutdown postponed.")
                self.show_error_overlay(
                    "Controller Still Stopping",
                    "The controller is still shutting down. Wait a moment, then close the shell again."
                )
                event.ignore()
                return

        if self.overlay_button_listener is not None:
            self.overlay_button_listener.stop()
            if not self.overlay_button_listener.wait(3000):
                log_warning("The Control Centre button listener did not stop in time.")
        monitor = getattr(self, "notification_monitor", None)
        if monitor is not None:
            monitor.stop()
        display = getattr(self, "_performance_display", None)
        if display is not None:
            display.shutdown()
        self.keyboard_manager.password_windows.stop()
        if self.shortcut_keyboard is not None:
            self.shortcut_keyboard.reject()
        if self.shortcut_keyboard_error is not None:
            self.shortcut_keyboard_error.reject()
        if hasattr(self, "clock_timer"):
            self.clock_timer.stop()
        if hasattr(self, "weather_timer"):
            self.weather_timer.stop()
        self.video_background.stop()
        if hasattr(self, "session_heartbeat_timer"):
            self.session_heartbeat_timer.stop()
        if hasattr(self, "app_switcher_widget"):
            self.app_switcher_widget.update_timer.stop()
        if self.browser_controller:
            self.browser_controller.close()
            self.browser_controller = None
        self.app_launcher.stop_managed_antimicrox()
        receiver = getattr(self, "_titans_cast_receiver", None)
        if receiver is not None:
            receiver.shutdown()
        recorder = getattr(self, "_screen_recorder", None)
        if recorder is not None:
            recorder.shutdown()
        cast_autosetup = getattr(self, "_titans_cast_autosetup", None)
        if cast_autosetup is not None:
            cast_autosetup.stop()
        cast_installer = getattr(self, "_titans_cast_installer", None)
        if cast_installer is not None and cast_installer.running:
            cast_installer.cancel()
        watcher = getattr(self, "kde_connect_watcher", None)
        if watcher is not None:
            watcher.stop()

        if hasattr(self, "privilege_manager"):
            self.privilege_manager.end_session()

        ntp_stop_event = getattr(self.home_info, "_ntp_stop_event", None)
        if ntp_stop_event is not None:
            ntp_stop_event.set()

        event.accept()

    def get_theme_color(self):
        """Resolve the selected theme name to its hex colour, defaulting to Crimson Red."""
        theme = self.config.get("_theme", "Crimson Red")
        custom_colors = self.config.get("_custom_colors", {})
        return custom_colors.get(theme, "#DC143C")

    def update_control_centre_shortcut(self, sequence):
        """Rebind the Control Centre shortcut, both in-window and globally."""
        shortcut = getattr(self, "_control_centre_shortcut", None)
        if shortcut is not None:
            shortcut.setKey(QKeySequence(sequence))
        listener = getattr(self, "global_shortcut_listener", None)
        if listener is not None:
            listener.set_shortcut(sequence)

    def show_control_centre_from_global_shortcut(self):
        """Open the Control Centre from the global shortcut when the shell is in the background, or in place of an open one."""
        overlay = getattr(self, "control_centre_overlay", None)
        overlay_is_open = overlay is not None and overlay.isVisible()
        if (
            QApplication.applicationState() != Qt.ApplicationState.ApplicationActive
            or overlay_is_open
        ):
            self.show_control_centre()

    def show_control_centre(self):
        """Open a new Control Centre. One that is open already, and may be hidden behind an app, closes first."""
        overlay = getattr(self, "control_centre_overlay", None)
        if overlay is not None and overlay.isVisible():
            if time.monotonic() - overlay.opened_at < CONTROL_CENTRE_REPEAT_SECONDS:
                return  # The same press, seen a second time.
            overlay.reject()
        if not modules.is_active(self.config, "control_centre"):
            return
        overlay = ControlCentreOverlay(self)
        self.control_centre_overlay = overlay

        def closed(_result):
            """Forget the overlay and give the controller back to the running app."""
            if getattr(self, "control_centre_overlay", None) is overlay:
                self.control_centre_overlay = None
            self.update_controller_capture()
            overlay.deleteLater()

        overlay.finished.connect(closed)
        self.update_controller_capture()
        overlay.open()
        if not self.isVisible() or not self.isActiveWindow():
            def raised(result):
                """Report when the window manager did not bring the overlay to the front."""
                if isinstance(result, Exception) or not result[0]:
                    log_warning(f"The Control Centre may be behind the open app: {result}")

            title = overlay.windowTitle()
            QTimer.singleShot(150, lambda: self.run_async(
                lambda: WindowActivationManager().raise_overlay(title), raised,
            ))

    def show_quick_settings(self):
        """Open the Quick Settings keycards from the Home gear button."""
        if getattr(self, "is_animating", False):
            return
        if not modules.is_active(self.config, "quick_settings"):
            self.show_settings_page()
            return
        overlay = getattr(self, "quick_settings_overlay", None)
        if overlay is not None and overlay.isVisible():
            overlay.reject()
            return
        overlay = QuickSettingsOverlay(self)
        self.quick_settings_overlay = overlay
        overlay.finished.connect(
            lambda _result, dialog=overlay: (
                setattr(self, "quick_settings_overlay", None),
                dialog.deleteLater(),
            ) if getattr(self, "quick_settings_overlay", None) is dialog else dialog.deleteLater()
        )
        overlay.open()

    def open_settings_section(self, section=None, tab=None):
        """Open the full settings menu, optionally at a section and a named tab.

        With no section the menu opens in the last-used Basic or Advanced mode.
        """
        if section is None:
            self.show_settings_page()
            return
        self.show_settings_page(section)
        if not tab:
            return
        settings_widget = getattr(self, "current_settings_widget", None)
        pages = getattr(settings_widget, "pages", None)
        page = pages.currentWidget() if pages is not None else None
        if page is None:
            return
        for tabs in page.findChildren(QTabWidget):
            for index in range(tabs.count()):
                if tabs.tabText(index) == tab:
                    tabs.setCurrentIndex(index)
                    return

    def apply_home_profile(self, name):
        """Activate the named home profile, persist it and rebuild the application tiles."""
        profiles = normalize_home_profiles(self.config)
        if name not in profiles:
            return False
        self.config["_active_home_profile"] = name
        self.config["_home_profiles"] = profiles
        self._home_page_index = 0
        self.save_config_file()
        self.refresh_applications_view()
        return True

    def animations_enabled(self):
        """Report whether animations are enabled and reduced motion is off."""
        return bool(
            self.config.get("_enable_animations", True)
            and not self.config.get("_reduce_motion", False)
        )

    def apply_accessibility_settings(self):
        """Apply accessibility settings: text scaling, the optional high-contrast
        palette, the Control Centre button visibility and dependent styles.
        """
        self.apply_button_style()
        self.update_control_centre_button()
        app = QApplication.instance()
        if app is None:
            return

        font = QFont(self._base_application_font)
        scale = text_scale_percent(self.config)
        app.setProperty("_text_scale", scale)
        if scale != 100:
            if font.pointSizeF() > 0:
                font.setPointSizeF(max(1.0, font.pointSizeF() * scale / 100))
            elif font.pixelSize() > 0:
                font.setPixelSize(max(1, round(font.pixelSize() * scale / 100)))
        app.setFont(font)
        for widget in app.allWidgets():
            if isinstance(widget, ThemedMessageBox):
                widget.apply_text_scale(scale)

        if self.config.get("_high_contrast", False):
            palette = QPalette()
            palette.setColor(QPalette.ColorRole.Window, QColor("#000000"))
            palette.setColor(QPalette.ColorRole.WindowText, QColor("#FFFFFF"))
            palette.setColor(QPalette.ColorRole.Base, QColor("#000000"))
            palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#000000"))
            palette.setColor(QPalette.ColorRole.Text, QColor("#FFFFFF"))
            palette.setColor(QPalette.ColorRole.Button, QColor("#000000"))
            palette.setColor(QPalette.ColorRole.ButtonText, QColor("#FFFFFF"))
            palette.setColor(QPalette.ColorRole.Highlight, QColor("#FFFF00"))
            palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#000000"))
            palette.setColor(QPalette.ColorRole.Link, QColor("#FFFF00"))
            app.setPalette(palette)
        else:
            app.setPalette(self._base_application_palette)

        self.update_settings_button_style()
        if hasattr(self, "home_focus_overlay"):
            self.home_focus_overlay.refresh()

    def get_border_radius(self):
        """Return the tile corner radius, honouring the sharp corner style."""
        if self.config.get("_corner_style", corner_style.ROUNDED) == corner_style.SHARP:
            return "0px"
        return button_style.tile_radius(self.config.get("_button_shape", "Rounded Square"))

    def apply_button_style(self):
        """Push the configured button shape, style and theme colour to the shared button styler."""
        button_style.set_button_style(
            self.config.get("_button_shape", "Rounded Square"),
            self.config.get("_button_style"),
            self.get_theme_color(),
        )

    def update_back_button_style(self):
        """Restyle the settings Back button with the current theme colour."""
        theme_color = self.get_theme_color()
        if hasattr(self, 'back_btn'):
            self.back_btn.setObjectName("shellBackButton")
            self.back_btn.setStyleSheet(load_stylesheet(theme_color=theme_color))

    def update_settings_button_style(self):
        """Restyle the bottom-bar buttons, power button and menu, and home tabs for the current theme and corner style."""
        theme_color = self.get_theme_color()
        border_radius = self.get_border_radius()
        bar_border_radius = (
            "0px"
            if self.config.get("_corner_style", corner_style.ROUNDED) == corner_style.SHARP
            else button_style.bar_radius(self.config.get("_button_shape", "Rounded Square"))
        )
        self.update_back_button_style()

        if hasattr(self, 'config_btn'):
            self.config_btn.setStyleSheet(
                load_stylesheet(
                    theme_color=theme_color,
                    border_radius=border_radius,
                    bar_border_radius=bar_border_radius,
                )
            )
        if hasattr(self, "control_centre_btn"):
            self.control_centre_btn.setStyleSheet(
                load_stylesheet(
                    theme_color=theme_color,
                    border_radius=border_radius,
                    bar_border_radius=bar_border_radius,
                )
            )

        if hasattr(self, 'power_btn'):
            self.power_btn.setObjectName("shellPowerButton")
            self.power_btn.setStyleSheet(
                load_stylesheet(theme_color=theme_color, border_radius=border_radius)
            )

        if hasattr(self, 'power_menu'):
            self.power_menu.setStyleSheet(load_stylesheet(theme_color=theme_color))
        if hasattr(self, "home_tabs"):
            self.home_tabs.setStyleSheet(
                tab_widget_stylesheet(theme_color)
                + "QTabWidget#homeTabs::pane { background: transparent; border: none; }"
                + "QTabWidget#homeTabs::tab-bar { alignment: center; }"
            )

    def _update_ntp_time(self, ntp_time):
        """Set the clock to a synchronised time (used by the Date & Time page, from its own thread)."""
        self.home_info._update_ntp_time(ntp_time)

    def refresh_weather(self):
        """Fetch the weather again (used by the Weather page)."""
        self.home_info.refresh_weather()

    def update_cast_label(self):
        """Show the Titans Cast name and state on Home (used by the Titans Cast page)."""
        self.integrations.update_cast_label()

    def update_power_button_display(self):
        """Show the chosen power icon (used by the appearance settings)."""
        self.power_actions.update_power_button_display()

    def init_video_background(self):
        """Start, restart or stop the background video (also used by the settings pages)."""
        self.video_background.init_video_background()

    def resizeEvent(self, event):
        """Keep the background and content layers sized to the window and refresh tile geometries."""
        super().resizeEvent(event)
        if hasattr(self, 'bg_label'):
            self.bg_label.setGeometry(self.rect())
        if hasattr(self, 'content_widget'):
            self.content_widget.setGeometry(self.rect())
        QTimer.singleShot(50, self.refresh_button_geometries)

    def home_tiles_room(self):
        """(width, height) between the title and the bottom bar of Home, for the tiles."""
        margins = self.main_layout.contentsMargins()
        used = margins.top() + margins.bottom()
        for index in range(self.main_layout.count()):
            item = self.main_layout.itemAt(index)
            if item.spacerItem() is None and item.widget() is not self.apps_container:
                # The page label counts also while it is hidden, so that the room stays the same.
                hint = item.widget().sizeHint() if item.widget() is not None else item.sizeHint()
                used += hint.height() + self.main_layout.spacing()
        return self.home_tab.width() - margins.left() - margins.right(), self.home_tab.height() - used

    def home_pages(self):
        """The names of the applications on each page of Home."""
        _scale, rows, columns = home_layouts.grid_fit(*self.home_tiles_room())
        return home_application_pages(self.config, rows * columns)

    def refresh_button_geometries(self):
        """Record each application tile's geometry so hover animations restore it correctly."""
        if self.apps_layout_kind != ROW and self.home_tiles_room() != self._home_tiles_room:
            tiles = [self.apps_layout.itemAt(index).widget() for index in range(self.apps_layout.count())]
            focused = QApplication.focusWidget()
            self.refresh_applications_view(
                animate=False, tile_to_focus=tiles.index(focused) if focused in tiles else 0
            )
            return
        if self.apps_layout_kind == CAROUSEL:
            return  # It does this itself while the tiles move.
        for i in range(self.apps_layout.count()):
            item = self.apps_layout.itemAt(i)
            if item and item.widget():
                btn = item.widget()
                if isinstance(btn, AnimatedShellButton):
                    btn.set_original_geometry(btn.geometry())

    def change_home_page(self, direction):
        """Flip to the adjacent page of application tiles, optionally sliding between snapshots of the old and new pages."""
        pages = self.home_pages()
        if len(pages) < 2:
            return False
        animate = (
            self.animations_enabled()
            and self.config.get("_home_page_animation", True)
            and self.apps_container.isVisible()
        )
        self.transitions.stop_home_page_slide()
        previous = self.apps_container.grab() if animate else None
        self._home_page_index = (self._home_page_index + direction) % len(pages)
        self.refresh_applications_view(animate=False, tile_to_focus=-1 if direction < 0 else 0)
        if previous is not None and not previous.isNull():
            self.transitions._animate_home_page_slide(previous, direction)
        return True

    def focus_application_tile(self, index=0):
        """Select a tile (-1 is the last one). While Home is not shown this waits, so that Settings keeps its focus."""
        tiles = [self.apps_layout.itemAt(position).widget() for position in range(self.apps_layout.count())]
        self._tile_focus_waiting = bool(tiles) and not tiles[index].isVisible()
        if tiles and not self._tile_focus_waiting:
            tiles[index].setFocus()

    def select_carousel_tile(self, tile):
        """Bring the tile that got the focus to the middle of the carousel."""
        if self.apps_layout_kind == CAROUSEL:
            self.apps_layout.select(self.apps_layout.indexOf(tile), self.animations_enabled())

    def focus_waiting_tile(self, *_args):
        """Select the first tile now that Home is shown, if the tiles were rebuilt while it was not."""
        if self._tile_focus_waiting:
            self.focus_application_tile()

    def refresh_applications_view(self, animate=True, tile_to_focus=0):
        """Rebuild the application tiles for the active home page and profile, applying current theme, shape and animation settings."""
        old_tiles = []
        while self.apps_layout.count():
            item = self.apps_layout.takeAt(0)
            widget = item.widget()
            if widget:
                old_tiles.append(widget)

        kind = home_layout(self.config)
        if kind != self.apps_layout_kind:
            self.apps_layout_kind = kind
            self.apps_layout = home_layouts.replace_layout(self.apps_container, kind)
        self._home_tiles_room = self.home_tiles_room()
        scale, rows, columns = home_layouts.grid_fit(*self._home_tiles_room)
        if kind == CAROUSEL:
            self.apps_layout.set_room(self._home_tiles_room[1])
        elif kind == GRID:
            self.apps_layout.setSpacing(round(home_layouts.SPACING * scale))

        theme_color = self.get_theme_color()
        border_radius = self.get_border_radius()
        enable_anim = self.animations_enabled()
        enable_glitch = self.config.get("_enable_glitch", False)
        self.update_settings_button_style()

        pages = home_application_pages(self.config, rows * columns)
        columns = home_layouts.grid_columns(len(pages[0]), rows, columns)
        self._home_page_index = min(self._home_page_index, len(pages) - 1)
        self.home_page_label.setText(f"Page {self._home_page_index + 1} / {len(pages)}")
        self.home_page_label.setVisible(len(pages) > 1)
        for index, name in enumerate(pages[self._home_page_index]):
            data = self.config[name]

            # In the carousel the movement of the tiles is the animation.
            btn = AnimatedShellButton(self, enable_animations=enable_anim and kind != CAROUSEL, enable_glitch=enable_glitch, theme_color=theme_color)
            btn.setText(name)

            icon_path = data.get("icon_path", "")
            if icon_path and Path(icon_path).exists():
                btn.setIcon(QIcon(icon_path))
            else:
                btn.setIcon(QIcon())

            btn.setObjectName("applicationTile")
            btn.setStyleSheet(
                load_stylesheet(theme_color=theme_color, border_radius=border_radius)
            )

            btn.clicked.connect(lambda checked, b=btn, app_data=data: b.play_click_animation(lambda: self.app_launcher.launch_app(app_data)))
            btn.selected.connect(lambda b=btn: self.select_carousel_tile(b))
            if kind == GRID:
                btn.set_scale(scale)
                self.apps_layout.addWidget(btn, index // columns, index % columns)
            else:
                self.apps_layout.addWidget(btn)
            # The layout would show it a moment later, and Qt gives the focus only to visible widgets.
            btn.show()

        if self.apps_layout.count():
            tile_to_focus = min(tile_to_focus, self.apps_layout.count() - 1)
            if kind == CAROUSEL:
                self.apps_layout.select(tile_to_focus % self.apps_layout.count())
        self.apps_layout.activate()
        self.focus_application_tile(tile_to_focus)
        for widget in old_tiles:  # Only now, so that the focus goes straight to the new tile.
            widget.hide()
            widget.deleteLater()

        QTimer.singleShot(100, self.refresh_button_geometries)
        if animate and self.home_tabs.currentWidget() is self.home_tab and self.home_page.isVisible():
            QTimer.singleShot(0, self.transitions.animate_home_transition)

    def connect_app_launcher(self):
        """Do what the app launcher asks for: it never changes the window or a widget itself."""
        self.app_launcher.failed.connect(self.show_error_overlay)
        self.app_launcher.cursor_failed.connect(self.keyboard_manager.show_wayland_virtual_input_error)
        self.app_launcher.started.connect(self.enter_sleep_state)
        self.app_launcher.keyboard_unneeded.connect(self.close_app_keyboard)
        self.app_launcher.control_centre_unneeded.connect(self.close_app_control_centre)
        self.app_launcher.restored.connect(self.leave_sleep_state)

    def close_app_keyboard(self):
        """Close the on-screen keyboard that was open over the application; one for a password window stays."""
        if self.shortcut_keyboard is not None and not self.password_keyboard_open():
            self.shortcut_keyboard.reject()

    def close_app_control_centre(self):
        """Close the Control Centre that was open over the application."""
        overlay = getattr(self, "control_centre_overlay", None)
        if overlay is not None:
            overlay.reject()

    def enter_sleep_state(self):
        """Hide the shell and stop its timers and video while an application runs."""
        log_info("Putting shell to sleep while the application is running.")
        self.shell_sleeping = True
        if hasattr(self, "clock_timer"):
            self.clock_timer.stop()
        self.video_background.stop()
        self.hide()

    def leave_sleep_state(self):
        """Show the shell after an application: restart the clock and video, and
        surface any pointer errors or a pending update restart prompt.
        """
        self.shell_sleeping = False
        self.update_controller_capture()
        self.controller_router.controller_back_suppressed_until = time.monotonic() + 1.0
        self.showFullScreen()
        self.focus_waiting_tile()
        if getattr(self, "kde_connect_watcher", None) is not None:
            self.kde_connect_watcher.check()
        QTimer.singleShot(0, self.finish_update_prompts)
        if hasattr(self, "clock_timer"):
            self.clock_timer.start(1000)
        self.home_info.update_clock_display()
        self.init_video_background()
        if self.browser_controller_error:
            error = self.browser_controller_error
            self.browser_controller_error = None
            self.show_error_overlay(
                "Controller Input Failed",
                f"External app controller input stopped working:\n{error}",
            )

    def show_settings_page(self, section=None):
        """Switch to the settings view, remembering a requested section; builds it
        immediately when animations are off and shows an isolated failure page
        if building the settings panel crashes.
        """
        if getattr(self, 'is_animating', False):
            return

        # The clicked-signal's bool argument is not a section name.
        self._pending_settings_section = section if isinstance(section, str) else None

        log_info("Opening Settings view.")
        enable_anim = self.animations_enabled()
        if not enable_anim:
            try:
                self.build_settings_view(self.config.get("_advanced_mode", False))
                self.stacked_widget.setCurrentWidget(self.settings_page)
                if hasattr(self, 'current_settings_widget') and hasattr(self.current_settings_widget, 'focus_current_menu_item'):
                    self.current_settings_widget.focus_current_menu_item()
                elif hasattr(self, 'back_btn'):
                    self.back_btn.setFocus()
            except Exception as e:
                import traceback
                tb = traceback.format_exc()
                log_critical(f"CRASH in show_settings_page: {e}", details=tb)
                traceback.print_exc()
                while self.settings_container.count():
                    item = self.settings_container.takeAt(0)
                    if item.widget():
                        item.widget().deleteLater()
                fallback = build_settings_failure_page("Settings panel", e, tb)
                self.current_settings_widget = fallback
                self.settings_container.addWidget(fallback)
                self.stacked_widget.setCurrentWidget(self.settings_page)
            return

        self.transitions.animate_transition_to_settings()

    def show_home_page(self):
        """Return to the home view, with or without the transition animation."""
        if getattr(self, 'is_animating', False):
            return

        log_info("Returning to Home Shell view.")
        enable_anim = self.animations_enabled()
        if not enable_anim:
            self.stacked_widget.setCurrentWidget(self.home_page)
            self.refresh_applications_view()
            return

        self.transitions.animate_transition_to_home()

    def open_configurator(self):
        """Open the settings view."""
        self.show_settings_page()

    def build_settings_view(self, is_advanced):
        """Build the Basic or Advanced settings widget inside the settings page,
        preserving the selected section; on failure an isolated diagnostic page
        is shown instead. Returns True when the settings widget loaded.
        """
        selected_section = getattr(self, "current_settings_widget", None)
        selected_section = getattr(selected_section, "current_section", "general")
        requested_section = getattr(self, "_pending_settings_section", None)
        self._pending_settings_section = None
        if requested_section:
            selected_section = requested_section
            # Date/time (NTP), Users and Modules settings only exist in the Advanced menu.
            if requested_section in ("ntp", "users", "modules", "notifications", "notification_inbox"):
                is_advanced = True

        while self.settings_container.count():
            item = self.settings_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        def on_toggle_advanced(checked):
            """Rebuild the settings in the requested mode and persist the choice when the rebuild succeeds."""
            log_info(f"Toggled settings advanced mode: {checked}")
            if self.build_settings_view(checked):
                self.config["_advanced_mode"] = checked
                self.save_config_file()
                self.current_settings_widget.focus_current_menu_item()
            else:
                self.back_btn.setFocus()

        try:
            if is_advanced:
                from Application.ui.Settings.Settings_Advanced import AdvancedSettingsWidget
                self.current_settings_widget = AdvancedSettingsWidget(
                    self, self, on_toggle_advanced, initial_section=selected_section
                )
            else:
                from Application.ui.Settings.Settings_Basic import BasicSettingsWidget
                self.current_settings_widget = BasicSettingsWidget(
                    self, self, on_toggle_advanced, initial_section=selected_section
                )
            self.back_btn = self.current_settings_widget.back_btn
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            log_critical(f"Failed to load {'Advanced' if is_advanced else 'Basic'} settings widget: {e}", details=tb)
            self.current_settings_widget = build_settings_failure_page(
                "Advanced settings" if is_advanced else "Basic settings",
                e,
                tb,
            )

            self.back_btn = QPushButton("Back to Shell", self.current_settings_widget)
            self.back_btn.clicked.connect(self.show_home_page)
            self.current_settings_widget.layout().addWidget(self.back_btn)
            self.settings_container.addWidget(self.current_settings_widget)
            return False

        self.settings_container.addWidget(self.current_settings_widget)
        return True

    def keyPressEvent(self, event):
        """Return to the home view when Escape is pressed on the settings page."""
        if event.key() == Qt.Key.Key_Escape:
            if hasattr(self, 'stacked_widget') and self.stacked_widget.currentWidget() == self.settings_page:
                self.show_home_page()
                return
        super().keyPressEvent(event)

def acquire_instance_lock():
    """Take the lock that stops a second Titans Shell for the same user.

    Returns the open lock file (keep it), None when it cannot be used, or
    False when Titans is already running. The lock ends with the process, also
    when it restarts itself.
    """
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime_dir:
        return None
    try:
        lock_file = open(os.path.join(runtime_dir, "titans-shell.lock"), "w", encoding="utf-8")
    except OSError as error:
        log_warning(f"Could not check for another Titans Shell: {error}")
        return None
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock_file.close()
        return False
    except OSError as error:
        log_warning(f"Could not check for another Titans Shell: {error}")
    return lock_file


def main(startup_screen=None):
    """Run Titans Shell: create the application and main window, dismiss the
    loading screen once the controller is ready (or after a timeout), and
    re-execute the shell when a restart was requested.
    """
    instance_lock = acquire_instance_lock()
    if instance_lock is False:
        if startup_screen is not None:
            startup_screen.close()
        print("Titans Shell is already running.", file=sys.stderr)
        if shutil.which("notify-send"):
            subprocess.Popen(["notify-send", "Titans Shell", "Titans Shell is already running."])
        sys.exit(0)
    try:
        app = QApplication(sys.argv)
        window = MainApp()
        window.show()
        if startup_screen is not None:
            def finish_startup():
                """Close the loading screen once and bring the shell window to the front."""
                nonlocal startup_screen
                if startup_screen is None:
                    return
                startup_screen.close()
                startup_screen = None
                window.raise_()
                window.activateWindow()

            def startup_timeout():
                """Dismiss the loading screen anyway if controller startup takes too long."""
                if startup_screen is not None:
                    log_warning("Controller startup timed out; continuing without waiting.")
                    finish_startup()

            if getattr(window, "_startup_controller_ready", True):
                QTimer.singleShot(0, finish_startup)
            else:
                window.startup_ready.connect(finish_startup)
                QTimer.singleShot(8000, startup_timeout)
        exit_code = app.exec()
    finally:
        if startup_screen is not None:
            startup_screen.close()
    if window._restart_requested:
        try:
            os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])
        except OSError as error:
            log_error(f"Could not restart Titans Shell: {error}")
            print(f"Could not restart Titans Shell: {error}", file=sys.stderr)
            exit_code = 1
    sys.exit(exit_code)


if __name__ == "__main__":
    main(_startup_screen)
