# -*- coding: utf-8 -*-
import os
import sys
import subprocess
import threading
import time
import shutil
import shlex
import signal
import hashlib

_startup_screen = None
if __name__ == "__main__":
    from Application.startup import start_startup_screen
    _startup_screen = start_startup_screen()

from datetime import datetime, timedelta
from pathlib import Path
try:
    import cv2
except Exception:  # OpenCV is optional (missing or broken install): without it the background stays static.
    cv2 = None
from PyQt6.QtWidgets import (
    QApplication, QWidget, QHBoxLayout, QPushButton, QVBoxLayout, QLabel,
    QDialog, QMessageBox, QToolButton, QMenu, QLineEdit,
    QStackedWidget, QGraphicsOpacityEffect, QTabWidget
)
from PyQt6.QtCore import (
    Qt, QTimer, QSize, QPropertyAnimation, QEasingCurve, QRect,
    pyqtSignal, QPoint, QParallelAnimationGroup
)
from PyQt6 import sip
from PyQt6.QtGui import (
    QImage, QPixmap, QIcon, QAction, QColor, QFont, QPalette, QKeySequence, QShortcut,
)
from .styles import load_stylesheet

from Application.ui.Settings.DebugLogging import (
    install_excepthook,
    log_critical,
    log_error,
    log_info,
    log_warning,
    record_debug_code,
)

install_excepthook()

from .core.config import (
    CONFIG_PATH,
    DEFAULT_CONFIG,
    DEFAULT_CONTROLLER_BINDINGS,
    DEFAULT_VIDEO_PATH,
    load_config,
    save_config,
)
from .core.session_manager import SessionManager
from .core.application_manager import ApplicationManager
from .core.window_activation import WindowActivationManager
from .core.website import website_arguments
from .core.controller import (
    PYGAME_AVAILABLE,
    PygameControllerThread,
    load_controller_bindings,
    map_raw_input,
)
from .core.global_shortcut import GlobalShortcutListener
from .core.browser_controller import (
    BrowserController,
    VirtualKeyboard,
    is_wayland_session,
    wayland_virtual_input_guidance,
)
from .core.proxy import proxy_environment
from .core.sound import NavigationSoundPlayer
from .core.time_sync import fetch_ntp_time, start_ntp_sync_thread
from .core.weather import fetch_current_weather
from .core.github_update import GitHubUpdateService
from .core import kde_connect
from .core import titans_cast
from .core import modules
from .ui.InstallApps import AppsHubWidget
from .ui.Settings.tab_style import tab_widget_stylesheet
from .ui.Settings.AsyncTask import TaskRunnerMixin, cleanup_all_tasks
from .ui.controller_navigation import (
    handle_focused_widget_input,
    handle_home_navigation,
    handle_modal_input,
    handle_popup_input,
    handle_settings_navigation,
)
from .ui.dialogs.app_editor import ApplicationEditorDialog
from .ui.dialogs.on_screen_keyboard import OnScreenKeyboard, focused_text_field
from .ui.dialogs.themed_message_box import ThemedMessageBox
from .ui.widgets.animated_button import AnimatedShellButton
from .ui.widgets.battery_indicator import BatteryIndicator
from .ui.widgets.wifi_indicator import WiFiIndicator
from .ui.widgets.app_switcher import AppSwitcherWidget
from .core.privilege_manager import get_privilege_manager
from .core.sudo_cache import get_credential_cache
from .core.home_profiles import home_application_pages, normalize_home_profiles
from .core.user_manager import current_user_display_name
from .core import button_style, corner_style
from .core.accessibility import text_scale_percent
from .ui.Settings.module_recovery import build_settings_failure_page
from .ui.Settings.controller_focus import SettingsFocusOverlay
from .ui.widgets.control_centre_overlay import ControlCentreOverlay
from .ui.widgets.quick_settings_overlay import QuickSettingsOverlay
from .ui.widgets.screensaver import Screensaver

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
        self._home_page_slide_group = None
        self._home_page_slide_overlay = None
        self.app_manager = ApplicationManager()
        self._shell_update_service = GitHubUpdateService(self)
        self._shell_update_service.installed.connect(self.offer_restart_after_update)
        self._shell_update_restart_pending = False
        self._restart_requested = False
        self._base_application_font = QApplication.font()
        self._base_application_palette = QApplication.palette()
        self.controller_capture_active = False
        self.active_app_process = None
        self.active_app_id = None
        self.active_app_controller_close_enabled = False
        self.active_app_is_firefox = False
        self.antimicrox_process = None
        self.controller_back_hold = None
        self.controller_back_hold_timer = QTimer(self)
        self.controller_back_hold_timer.setSingleShot(True)
        self.controller_back_hold_timer.setInterval(1200)
        self.controller_back_hold_timer.timeout.connect(self.close_active_app_on_back_hold)
        self.browser_controller = None
        self.browser_controller_error = None
        self.shortcut_keyboard = None
        self.shortcut_keyboard_error = None
        self.shell_sleeping = False
        self._controller_enabled = PYGAME_AVAILABLE and modules.is_active(self.config, "controller")
        self._startup_controller_ready = not self._controller_enabled
        self.controller_back_suppressed_until = 0.0
        self.reload_controller_profile()
        self.cap = None
        self.background_video_active = False
        # (synchronised time, CLOCK_BOOTTIME reading) pair; see shell_time().
        self._clock_reference = (datetime.now().astimezone(), time.clock_gettime(time.CLOCK_BOOTTIME))

        # Initialize privilege escalation (polkit/sudo with credential caching)
        self.privilege_manager = get_privilege_manager()
        self.credential_cache = get_credential_cache()

        self.app_finished_signal.connect(self.on_app_finished)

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
        self.setup_on_screen_keyboard_shortcut()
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
        self.start_ntp_sync_thread()
        self.setup_kde_connect()

        if self._controller_enabled:
            self.controller_thread = PygameControllerThread(self)
            self.controller_thread.initialized.connect(self.controller_initialized)
            self.controller_thread.controller_input.connect(self.handle_mapped_controller_input)
            self.controller_thread.button_pressed.connect(self.handle_controller_button_pressed)
            self.controller_thread.button_released.connect(self.handle_controller_button_released)
            self.controller_thread.controller_removed.connect(self.handle_controller_removed)
            self.controller_thread.controllers_reset.connect(self.cancel_controller_back_hold)
            self.controller_thread.axis_repeat.connect(self.handle_controller_axis_repeat)
            self.controller_thread.keyboard_shortcut.connect(self.toggle_shortcut_keyboard)
            self.controller_thread.browser_pointer.connect(self.handle_browser_pointer)
            self.controller_thread.browser_pointer_error.connect(self.handle_browser_pointer_error)
            self.controller_thread.start()

    def controller_initialized(self):
        """Mark controller startup as complete and signal that the shell is ready."""
        self._startup_controller_ready = True
        self.startup_ready.emit()

    def reload_controller_profile(self):
        """Reload controller button/axis bindings from the configured profile."""
        profile_name = self.config.get("_controller_profile", "Xbox Controller.json")
        self.controller_bindings = load_controller_bindings(profile_name)

    def handle_controller_axis_repeat(self, input_name):
        """Treat repeated analogue-stick motion as up/down navigation while no binding capture is active."""
        if (
            not self.controller_capture_active
            and map_raw_input(input_name, self.controller_bindings) in ("up", "down")
        ):
            self.handle_controller_input(input_name)

    def handle_controller_button_pressed(self, instance_id, button):
        """Start the back-hold timer when Back is pressed while an application is
        running, so holding the button can close that application.
        """
        if (
            self.controller_back_hold is None
            and not self.controller_capture_active
            and self.shortcut_keyboard is None
            and self.shortcut_keyboard_error is None
            and self.shell_sleeping
            and self.active_app_process is not None
            and self.active_app_controller_close_enabled
            and map_raw_input(f"button:{button}", self.controller_bindings) == "back"
        ):
            self.controller_back_hold = (instance_id, button)
            self.controller_back_hold_timer.start()

    def handle_controller_button_released(self, instance_id, button):
        """Cancel a pending back-hold when the held button is released."""
        if self.controller_back_hold == (instance_id, button):
            self.cancel_controller_back_hold()

    def handle_controller_removed(self, instance_id):
        """Cancel a pending back-hold when the controller that started it disconnects."""
        if self.controller_back_hold is not None and self.controller_back_hold[0] == instance_id:
            self.cancel_controller_back_hold()

    def cancel_controller_back_hold(self):
        """Stop the back-hold timer and forget the held button."""
        self.controller_back_hold_timer.stop()
        self.controller_back_hold = None

    def close_active_app_on_back_hold(self):
        """Terminate the running application after controller Back has been held
        long enough, unless the shell state changed since the hold began.
        """
        held = self.controller_back_hold
        self.controller_back_hold = None
        process = self.active_app_process
        if (
            held is None or not self.shell_sleeping or self.controller_capture_active
            or self.shortcut_keyboard is not None or self.shortcut_keyboard_error is not None
            or process is None or not self.active_app_controller_close_enabled
        ):
            return
        log_info("Closing the launched application after holding controller Back.")
        self.terminate_active_app()

    def terminate_active_app(self):
        """Ask the running application's whole process group to exit.

        Apps are started in their own session, so signalling the group also
        closes helper processes a launcher (for example Steam) spawned.
        """
        process = self.active_app_process
        if process is None or process.poll() is not None:
            return
        try:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                return
            except PermissionError:
                process.terminate()
            if getattr(self, "active_app_id", None) is not None:
                self.app_manager.mark_app_stopping(self.active_app_id)
        except OSError as error:
            log_error(f"Failed to close launched application: {error}", details=str(error))

    def handle_mapped_controller_input(self, input_name, is_x):
        """Route mapped controller input: wake the screensaver first, let the X
        button act as backspace on an open on-screen keyboard, then dispatch
        the input to the main controller handler.
        """
        screensaver = getattr(self, "screensaver", None)
        if screensaver is not None and screensaver.activity():
            return
        if not self.controller_capture_active and is_x and self.shortcut_keyboard_error is None:
            keyboard = self.shortcut_keyboard
            if keyboard is None:
                modal = QApplication.activeModalWidget()
                keyboard = modal if isinstance(modal, OnScreenKeyboard) else None
            if keyboard is not None:
                keyboard.backspace()
                return
        self.handle_controller_input(input_name)

    def handle_controller_input(self, input_name):
        """Central controller dispatch: translate raw input into an action and route
        it to the on-screen keyboard, a sleeping shell's external app controls,
        dialogs, menus, settings or home navigation, in priority order.
        """
        if self.controller_capture_active:
            return
        action = map_raw_input(input_name, self.controller_bindings)
        if self.shortcut_keyboard_error is not None:
            if action in ("select", "back"):
                self.shortcut_keyboard_error.accept()
            return
        if self.shortcut_keyboard is not None:
            if action:
                self.shortcut_keyboard.handle_controller_action(action)
            return
        if not self.shell_sleeping and not self.isHidden() and QApplication.activeWindow() is None:
            return
        if self.shell_sleeping or self.isHidden():
            if (
                action == "close_app"
                and self.active_app_controller_close_enabled
                and self.active_app_process is not None
            ):
                if self.active_app_process.poll() is None:
                    log_info("Closing the launched application from controller close-app input.")
                    self.terminate_active_app()
            elif action and self.browser_controller:
                try:
                    if action == "back" and getattr(self, "active_app_is_firefox", False):
                        self.browser_controller.browser_back()
                    else:
                        self.browser_controller.handle_action(action)
                except OSError as error:
                    self.disable_browser_controller(error)
            return
        if action == "control_centre":
            active_modal = QApplication.activeModalWidget()
            if active_modal is None or active_modal is getattr(self, "control_centre_overlay", None):
                self.show_control_centre()
            return
        if action == "back" and time.monotonic() < self.controller_back_suppressed_until:
            return
        if self.handle_power_menu_input(action):
            return
        if handle_popup_input(action, ignore=self.power_menu):
            return
        if handle_modal_input(action):
            return
        if self.handle_confirmation_dialog_input(action):
            return
        if action and self.stacked_widget.currentWidget() == self.settings_page:
            settings_widget = getattr(self, "current_settings_widget", None)
            if hasattr(settings_widget, "nav_buttons") and handle_settings_navigation(settings_widget, action):
                return
        if action and self.stacked_widget.currentWidget() == self.home_page:
            if handle_home_navigation(self, action):
                return
        if action and handle_focused_widget_input(action):
            return
        if action in ("right", "down"):
            self.focusNextChild()
        elif action in ("left", "up"):
            self.focusPreviousChild()
        elif action in ("previous_tab", "next_tab"):
            settings_widget = getattr(self, "current_settings_widget", None)
            direction = -1 if action == "previous_tab" else 1
            if self.stacked_widget.currentWidget() == self.settings_page and hasattr(settings_widget, "navigate_embedded_tabs"):
                settings_widget.navigate_embedded_tabs(direction)

            elif self.stacked_widget.currentWidget() == self.home_page and self.applications_module_enabled():
                self.home_tabs.setCurrentIndex((self.home_tabs.currentIndex() + direction) % self.home_tabs.count())
        elif action == "select":
            focused = QApplication.focusWidget()
            if isinstance(focused, (QPushButton, QToolButton, AnimatedShellButton)):
                focused.click()
        elif action == "back":
            modal_dialog = QApplication.activeModalWidget()
            if modal_dialog:
                modal_dialog.reject()
            elif hasattr(self, 'stacked_widget') and self.stacked_widget.currentWidget() == self.settings_page:
                self.show_home_page()
            else:
                self.exit_shell()

    def handle_browser_pointer(self, x, y, left_trigger, right_trigger):
        """Forward analogue pointer motion and triggers to the external app cursor while an application is running."""
        if self.shell_sleeping and self.browser_controller:
            try:
                self.browser_controller.handle_pointer(
                    x, y, left_trigger, right_trigger,
                    self.config.get("_browser_cursor_sensitivity", 18),
                )
            except OSError as error:
                self.disable_browser_controller(error)

    def setup_on_screen_keyboard_shortcut(self):
        """Register the Ctrl+Alt+K shortcut, both inside the shell window and globally, to toggle the on-screen keyboard."""
        self._on_screen_keyboard_shortcut = QShortcut(QKeySequence("Ctrl+Alt+K"), self)
        self._on_screen_keyboard_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._on_screen_keyboard_shortcut.activated.connect(self.toggle_shortcut_keyboard)
        self.global_keyboard_shortcut_listener = GlobalShortcutListener("Ctrl+Alt+K", self)
        self.global_keyboard_shortcut_listener.shortcut_activated.connect(
            self.toggle_keyboard_from_global_shortcut
        )
        if modules.is_active(self.config, "global_shortcuts"):
            self.global_keyboard_shortcut_listener.start()

    def toggle_keyboard_from_global_shortcut(self):
        """Toggle the on-screen keyboard from the global shortcut only when the shell itself is not the active window."""
        if QApplication.applicationState() != Qt.ApplicationState.ApplicationActive:
            self.toggle_shortcut_keyboard()

    def toggle_shortcut_keyboard(self):
        """Toggle the on-screen keyboard: close it if open, otherwise open it for
        the focused text field, or with a virtual input device when an external
        application is in the foreground.
        """
        if self.controller_capture_active:
            return
        if self.shortcut_keyboard_error is not None:
            self.shortcut_keyboard_error.accept()
            return
        if self.shortcut_keyboard is not None:
            self.shortcut_keyboard.reject()
            return
        external = self.shell_sleeping or self.isHidden() or QApplication.activeWindow() is None
        field = None if external else focused_text_field()
        device = None
        owned_device = False
        if external:
            device = self.browser_controller
            if device is None:
                try:
                    device = VirtualKeyboard()
                    owned_device = True
                except Exception as error:
                    log_error(f"Could not enable external on-screen keyboard: {error}")
                    message = (
                        "External text entry requires python-evdev and write access "
                        f"to /dev/uinput:\n{error}"
                    )
                    if is_wayland_session():
                        self.show_wayland_virtual_input_error(message)
                    else:
                        self.show_shortcut_keyboard_error(message)
                    return
            dialog = OnScreenKeyboard(
                None, "Type in active application", theme_color=self.get_theme_color(),
                appearance=self.config,
                input_device=device,
            )
        else:
            if field is None:
                self.show_error_overlay(
                    "On-screen Keyboard",
                    "Select a text field first, then press Ctrl+Alt+K or Xbox + B.",
                )
                return
            dialog = OnScreenKeyboard(
                field.window(), field.placeholderText() or "Enter text", field.text(),
                field.echoMode() != QLineEdit.EchoMode.Normal, theme_color=self.get_theme_color(),
                appearance=self.config,
                target_field=field,
            )
        self.shortcut_keyboard = dialog
        dialog.input_failed.connect(
            lambda error: self.handle_shortcut_keyboard_input_failure(dialog, device, error)
        )
        dialog.finished.connect(
            lambda _result: self.finish_shortcut_keyboard(dialog, device, owned_device)
        )
        if external:
            dialog.show_without_focus()
        else:
            dialog.open()

    def finish_shortcut_keyboard(self, dialog, device, owned_device):
        """Clear keyboard state and release the owned virtual input device once the on-screen keyboard dialog closes."""
        if self.shortcut_keyboard is not dialog:
            return
        self.shortcut_keyboard = None
        if owned_device:
            device.close()
        dialog.deleteLater()

    def handle_shortcut_keyboard_input_failure(self, dialog, device, error):
        """Close the on-screen keyboard after an input failure and surface the error with platform-appropriate guidance."""
        if self.shortcut_keyboard is dialog:
            dialog.reject()
        if isinstance(error, OSError) and device is self.browser_controller:
            self.disable_browser_controller(error)
        else:
            log_error(f"External keyboard input failed: {error}")
            if is_wayland_session():
                self.show_wayland_virtual_input_error(str(error))
            else:
                self.show_shortcut_keyboard_error(str(error))

    def show_shortcut_keyboard_error(self, message):
        """Show a frameless, always-on-top OK dialog describing an on-screen keyboard failure."""
        dialog = ThemedMessageBox(None, title="On-screen Keyboard", message=message, theme_color=self.get_theme_color())
        dialog.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        dialog.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        dialog.no_btn.hide()
        dialog.yes_btn.setText("OK")
        self.shortcut_keyboard_error = dialog

        def closed(_result):
            """Forget the error dialog and schedule it for deletion once dismissed."""
            self.shortcut_keyboard_error = None
            dialog.deleteLater()

        dialog.finished.connect(closed)
        dialog.show()

    def show_wayland_virtual_input_error(self, message):
        """Record a debug code and show Wayland-specific guidance when virtual input fails under Wayland."""
        if not is_wayland_session():
            self.show_shortcut_keyboard_error(message)
            return
        record_debug_code(
            "WAYLAND-UINPUT-001",
            "Wayland Input",
            "Virtual input failed on Wayland",
            str(message),
        )
        self.show_shortcut_keyboard_error(wayland_virtual_input_guidance(message))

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
            self.show_wayland_virtual_input_error(str(error))

    def handle_confirmation_dialog_input(self, action):
        """Move focus between a confirmation dialog's buttons with left/right controller input."""
        if action not in ("left", "right"):
            return False

        dialog = QApplication.activeModalWidget()
        if dialog is None:
            return False

        if isinstance(dialog, ThemedMessageBox):
            (dialog.no_btn if action == "left" else dialog.yes_btn).setFocus()
            return True

        if isinstance(dialog, QMessageBox):
            no_button = dialog.button(QMessageBox.StandardButton.No)
            yes_button = dialog.button(QMessageBox.StandardButton.Yes)
            if no_button and yes_button:
                (no_button if action == "left" else yes_button).setFocus()
                return True

            buttons = dialog.buttons()
            if len(buttons) > 1:
                current_button = QApplication.focusWidget()
                current_index = buttons.index(current_button) if current_button in buttons else 0
                direction = -1 if action == "left" else 1
                buttons[(current_index + direction) % len(buttons)].setFocus()
            return True

        return True

    def handle_power_menu_input(self, action):
        """Navigate and activate entries of the open power menu with controller input."""
        if not self.power_menu.isVisible():
            return False

        available_actions = [
            menu_action for menu_action in self.power_menu.actions()
            if menu_action.isEnabled() and not menu_action.isSeparator()
        ]
        if not available_actions:
            return True

        if action in ("up", "left", "down", "right"):
            current_action = self.power_menu.activeAction()
            current_index = available_actions.index(current_action) if current_action in available_actions else 0
            direction = -1 if action in ("up", "left") else 1
            next_index = (current_index + direction) % len(available_actions)
            self.power_menu.setActiveAction(available_actions[next_index])
        elif action == "select":
            selected_action = self.power_menu.activeAction()
            if selected_action in available_actions:
                self.power_menu.close()
                selected_action.trigger()
        elif action == "back":
            self.power_menu.close()
        return True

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

    def create_home_info_layout(self):
        """Build the bottom-left column with the weather, clock and shell version labels."""
        flat_style = (
            "QPushButton {"
            "background: transparent; border: none; padding: 0px;"
            "color: #AAAAAA; font-size: 15px; font-weight: bold; text-align: left;"
            "}"
            "QPushButton:hover, QPushButton:focus { color: #FFFFFF; }"
        )
        self.weather_label = QPushButton("Current weather\nSet a city and country in Settings > Weather")
        self.weather_label.setObjectName("shellWeather")
        self.weather_label.setFlat(True)
        self.weather_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.weather_label.setStyleSheet(flat_style)
        self.weather_label.clicked.connect(lambda: self.show_settings_page("weather"))

        self.clock_label = QPushButton("Loading Time...")
        self.clock_label.setObjectName("shellClock")
        self.clock_label.setFlat(True)
        self.clock_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clock_label.setStyleSheet(flat_style)
        self.clock_label.clicked.connect(lambda: self.show_settings_page("ntp"))

        self.cast_label = QPushButton("Cast to: Titans Cast")
        self.cast_label.setObjectName("shellCast")
        self.cast_label.setFlat(True)
        self.cast_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cast_label.setStyleSheet(flat_style)
        self.cast_label.clicked.connect(lambda: self.show_settings_page("titans_cast"))
        self.weather_label.setVisible(modules.is_active(self.config, "weather"))
        self.setup_titans_cast(startup=True)

        self.version_label = QLabel()
        self.version_label.setObjectName("shellVersion")
        self.version_label.setStyleSheet(
            "background: transparent; color: #AAAAAA; font-size: 15px; font-weight: bold;"
        )
        self.update_home_version()
        self._shell_update_service.changed.connect(self.update_home_version)

        layout = QVBoxLayout()
        layout.setSpacing(8)
        layout.addWidget(self.weather_label)
        layout.addWidget(self.clock_label)
        layout.addWidget(self.cast_label)
        layout.addWidget(self.version_label)
        return layout

    def setup_titans_cast(self, startup=False):
        """Start or stop the Titans Cast integration to match its module switch."""
        receiver = getattr(self, "_titans_cast_receiver", None)
        if not modules.is_active(self.config, "titans_cast"):
            if receiver is not None:
                receiver.shutdown()
                receiver.changed.disconnect(self.update_cast_label)
                receiver.deleteLater()
                self._titans_cast_receiver = None
            self.update_cast_label()
            return
        if receiver is None:
            receiver = titans_cast.receiver_for(self)
            receiver.changed.connect(self.update_cast_label)
            if startup and self.config.get("_titans_cast_autostart", False):
                QTimer.singleShot(0, receiver.start)
        self.update_cast_label()

    def setup_kde_connect(self):
        """Start or stop listening for KDE Connect devices to match the module switch."""
        watcher = getattr(self, "kde_connect_watcher", None)
        if not modules.is_active(self.config, "kde_connect"):
            if watcher is not None:
                watcher.stop()
                watcher.deleteLater()
                self.kde_connect_watcher = None
            self.show_kde_connect_requests([])
            return
        if watcher is None:
            watcher = kde_connect.KdeConnectWatcher(self)
            watcher.requests.connect(self.show_kde_connect_requests)
            self.kde_connect_watcher = watcher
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
        if self.shell_sleeping:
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
            self, title="KDE Connect",
            message=f"{device.name} wants to pair with this PC.\n\nKey: {device.key}\n"
                    "Only accept if the same key is shown on that device.",
            theme_color=self.get_theme_color(),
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
                    self.show_error_overlay("KDE Connect", f"Could not pair: {outcome}")
            else:
                log_info(f"KDE Connect pairing with {device.name} {'accepted' if accepted else 'rejected'}.")
            watcher = getattr(self, "kde_connect_watcher", None)
            if watcher is not None:
                watcher.check()

        self.run_async(lambda: answer(device.id), finished)

    def update_cast_label(self):
        """Show the Titans Cast receiver name and state on the Home screen."""
        if not hasattr(self, "cast_label"):
            return
        receiver = getattr(self, "_titans_cast_receiver", None)
        if receiver is None or not self.config.get("_titans_cast_show_home", True):
            self.cast_label.setVisible(False)
            return
        self.cast_label.setVisible(True)
        self.cast_label.setText(f"Cast to: {receiver.name()}\n{receiver.state_text()}")

    def apply_module(self, key):
        """Apply a module switched on or off in Settings > Modules to the running shell."""
        if key == "background_video":
            self.init_video_background()
        elif key == "weather":
            self.weather_label.setVisible(modules.is_active(self.config, "weather"))
            self.refresh_weather()
        elif key == "titans_cast":
            self.setup_titans_cast()
        elif key == "kde_connect":
            self.setup_kde_connect()
        elif key == "screensaver":
            screensaver = getattr(self, "screensaver", None)
            if screensaver is not None and not modules.is_active(self.config, "screensaver"):
                screensaver.stop()
        elif key == "applications":
            self.apply_applications_module()
        elif key == "time_sync":
            if modules.is_active(self.config, "time_sync"):
                self.start_ntp_sync_thread()
            else:
                self.stop_ntp_sync_thread()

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
        self.update_content_background()
        self.content_widget.show()

        root_layout = QVBoxLayout(self.content_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)

        self.stacked_widget = QStackedWidget(self.content_widget)
        root_layout.addWidget(self.stacked_widget)

        # ================= PAGE 0: HOME SHELL PAGE =================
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
        self.app_switcher_widget.app_selected.connect(self.activate_managed_app)
        self.home_tabs.addTab(self.app_switcher_widget, "Running Apps")
        home_page_layout.addWidget(self.home_tabs)
        self.apply_applications_module()
        self.home_tabs.currentChanged.connect(self.animate_home_transition)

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

        self.power_btn = QToolButton(self)
        self.power_btn.setFixedSize(65, 65)
        self.power_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)

        self.power_menu = QMenu(self)
        self.power_menu.setObjectName("powerMenu")
        self.power_menu.setStyleSheet(load_stylesheet(theme_color=self.get_theme_color()))

        action_exit = QAction("Exit Shell", self)
        action_exit.triggered.connect(self.exit_shell)

        action_sleep = QAction("Sleep", self)
        action_sleep.triggered.connect(self.trigger_sleep)

        action_restart = QAction("Restart", self)
        action_restart.triggered.connect(self.trigger_restart)

        action_shutdown = QAction("Shutdown", self)
        action_shutdown.triggered.connect(self.trigger_shutdown)

        self.power_menu.addAction(action_exit)
        self.power_menu.addAction(action_sleep)
        self.power_menu.addAction(action_restart)
        self.power_menu.addAction(action_shutdown)
        self.power_menu.aboutToShow.connect(
            lambda: self.power_menu.setActiveAction(self.power_menu.actions()[0])
        )

        self.power_btn.setMenu(self.power_menu)
        self.update_power_button_display()
        self.battery_indicator = BatteryIndicator(self.config, self)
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

        bottom_layout = QHBoxLayout()
        bottom_layout.addLayout(self.create_home_info_layout())

        self.config_btn = QPushButton("⚙ Settings")
        self.config_btn.setObjectName("shellSettingsButton")
        self.update_settings_button_style()
        self.config_btn.clicked.connect(self.show_quick_settings)
        bottom_layout.addStretch()
        self.control_centre_btn = QPushButton("☰ Control Centre")
        self.control_centre_btn.setObjectName("shellSettingsButton")
        self.update_settings_button_style()
        self.control_centre_btn.clicked.connect(self.show_control_centre)
        self.control_centre_btn.setVisible(
            self.config.get("_show_control_centre_button", False)
        )
        bottom_layout.addWidget(
            self.control_centre_btn,
            alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
        )
        bottom_layout.addWidget(self.config_btn, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)

        self.apps_container = QWidget()
        self.apps_layout = QHBoxLayout(self.apps_container)
        margin = AnimatedShellButton.ANIMATION_MARGIN
        self.apps_layout.setContentsMargins(margin, margin, margin, margin)
        self.apps_layout.setSpacing(35)
        self.apps_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.main_layout.addWidget(self.apps_container)
        self.home_page_label = QLabel()
        self.home_page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.home_page_label.setStyleSheet("color: #AAAAAA; background: transparent;")
        self.main_layout.addWidget(self.home_page_label)

        self.refresh_applications_view()

        self.main_layout.addStretch()
        self.main_layout.addLayout(bottom_layout)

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

        self.content_widget.raise_()

        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.update_clock_display)
        self.clock_timer.start(1000)
        self.update_clock_display()

        self.weather_timer = QTimer(self)
        self.weather_timer.timeout.connect(self.refresh_weather)
        self.weather_timer.start(30 * 60 * 1000)
        self.refresh_weather()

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
        if not self.shell_sleeping:
            QTimer.singleShot(0, self.prompt_restart_after_update)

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

        if self.shortcut_keyboard is not None:
            self.shortcut_keyboard.reject()
        if self.shortcut_keyboard_error is not None:
            self.shortcut_keyboard_error.reject()
        if hasattr(self, "clock_timer"):
            self.clock_timer.stop()
        if hasattr(self, "weather_timer"):
            self.weather_timer.stop()
        if hasattr(self, "video_timer"):
            self.video_timer.stop()
        if hasattr(self, "session_heartbeat_timer"):
            self.session_heartbeat_timer.stop()
        if hasattr(self, "app_switcher_widget"):
            self.app_switcher_widget.update_timer.stop()
        if self.browser_controller:
            self.browser_controller.close()
            self.browser_controller = None
        self.stop_managed_antimicrox()
        receiver = getattr(self, "_titans_cast_receiver", None)
        if receiver is not None:
            receiver.shutdown()
        cast_installer = getattr(self, "_titans_cast_installer", None)
        if cast_installer is not None and cast_installer.running:
            cast_installer.cancel()
        watcher = getattr(self, "kde_connect_watcher", None)
        if watcher is not None:
            watcher.stop()
        if self.cap:
            self.cap.release()
            self.cap = None

        # Clean up credential cache on app exit
        if hasattr(self, "credential_cache"):
            self.credential_cache.destroy()
        if hasattr(self, "privilege_manager"):
            self.privilege_manager.end_session()

        ntp_stop_event = getattr(self, "_ntp_stop_event", None)
        if ntp_stop_event is not None:
            ntp_stop_event.set()

        event.accept()

    def trigger_sleep(self):
        """Ask for confirmation, then run the configured system sleep command."""
        theme_color = self.get_theme_color()
        dialog = ThemedMessageBox(
            self,
            title="Sleep System",
            message="Are you sure you want to put the system to sleep?",
            theme_color=theme_color
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            sleep_cmd = self.config.get("_sleep_command", "systemctl suspend")
            log_info(f"Executing system sleep command: '{sleep_cmd}'")
            try:
                subprocess.Popen(shlex.split(sleep_cmd))
            except Exception as e:
                log_error(f"Failed to execute sleep command '{sleep_cmd}': {e}", details=str(e))
                self.show_error_overlay("Sleep Failed", f"Could not execute sleep command:\n{e}")

    def trigger_restart(self):
        """Ask for confirmation, then run the configured system restart command and close the shell."""
        theme_color = self.get_theme_color()
        dialog = ThemedMessageBox(
            self,
            title="Restart System",
            message="Are you sure you want to restart the system?",
            theme_color=theme_color
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            restart_cmd = self.config.get("_restart_command", "systemctl reboot")
            log_info(f"Executing system restart command: '{restart_cmd}'")
            try:
                subprocess.Popen(shlex.split(restart_cmd))
                self.close()
            except Exception as e:
                log_error(f"Failed to execute restart command '{restart_cmd}': {e}", details=str(e))
                self.show_error_overlay("Restart Failed", f"Could not execute restart command:\n{e}")

    def trigger_shutdown(self):
        """Ask for confirmation, then run the configured system shutdown command and close the shell."""
        theme_color = self.get_theme_color()
        dialog = ThemedMessageBox(
            self,
            title="Shutdown System",
            message="Are you sure you want to shut down the system?",
            theme_color=theme_color
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            power_cmd = self.config.get("_power_command", "systemctl poweroff")
            log_info(f"Executing system shutdown command: '{power_cmd}'")
            try:
                subprocess.Popen(shlex.split(power_cmd))
                self.close()
            except Exception as e:
                log_error(f"Failed to execute power command '{power_cmd}': {e}", details=str(e))
                self.show_error_overlay("Shutdown Failed", f"Could not execute power command:\n{e}")

    def update_power_button_display(self):
        """Show the configured power icon on the power button, or a power glyph when none is set."""
        if not hasattr(self, 'power_btn'):
            return
        power_icon_path = self.config.get("_power_icon_path", "")
        if power_icon_path and Path(power_icon_path).exists():
            self.power_btn.setText("")
            self.power_btn.setIcon(QIcon(power_icon_path))
            self.power_btn.setIconSize(QSize(32, 32))
        else:
            self.power_btn.setIcon(QIcon())
            self.power_btn.setText("⏻")

    def start_ntp_sync_thread(self):
        """Start the background thread that periodically synchronises the clock over NTP."""
        if not modules.is_active(self.config, "time_sync"):
            return
        self.stop_ntp_sync_thread()
        self._ntp_stop_event = threading.Event()
        self._ntp_thread = start_ntp_sync_thread(
            self.config,
            self._ntp_stop_event,
            lambda ntp_time, stopped=self._ntp_stop_event: (
                None if stopped.is_set() else self._update_ntp_time(ntp_time)
            ),
        )

    def stop_ntp_sync_thread(self):
        """Stop NTP syncing and go back to the system clock."""
        stop_event = getattr(self, "_ntp_stop_event", None)
        if stop_event is not None:
            stop_event.set()
            self._ntp_stop_event = None
        self._clock_reference = (datetime.now().astimezone(), time.clock_gettime(time.CLOCK_BOOTTIME))

    def _update_ntp_time(self, ntp_time):
        """Anchor the clock to a freshly synchronised NTP time (safe from any thread)."""
        self._clock_reference = (ntp_time, time.clock_gettime(time.CLOCK_BOOTTIME))

    @property
    def current_ntp_time(self):
        """Synchronised time now: the last NTP time plus boot-clock time elapsed since.

        CLOCK_BOOTTIME keeps counting while an app runs and through suspend, so the
        Home clock no longer freezes or drifts between NTP syncs.
        """
        reference, boot_seconds = self._clock_reference
        elapsed = time.clock_gettime(time.CLOCK_BOOTTIME) - boot_seconds
        return reference + timedelta(seconds=elapsed)

    def update_clock_display(self):
        """Show the synchronised time formatted per the configured time format."""
        now = self.current_ntp_time
        country = self.config.get("_ntp_country", "New Zealand")
        time_format = self.config.get("_time_format", "12-Hour (AM/PM)")

        if time_format == "24-Hour":
            time_str = now.strftime("%H:%M:%S")
        else:
            time_str = now.strftime("%I:%M:%S %p")

        formatted_time = f"{now.strftime('%A, %d %B %Y')}  –  {time_str} ({country})"
        self.clock_label.setText(formatted_time)

    def refresh_weather(self):
        """Fetch the weather for the configured location asynchronously and update the home label."""
        if not modules.is_active(self.config, "weather"):
            return
        city = self.config.get("_weather_city", "").strip()
        country = self.config.get("_weather_country", "").strip()
        if not city and not country:
            self.weather_label.setText(
                "Current weather\nSet a city and country in Settings > Weather"
            )
            return
        if not city or not country:
            self.weather_label.setText("Current weather\nComplete your location in Settings > Weather")
            return

        temperature_unit = self.config.get("_weather_temperature_unit", "Celsius")
        self.weather_label.setText(f"Current weather\nLoading {city}, {country}...")

        def update_weather(result):
            """Show the fetched weather on the home label, or a failure note."""
            if isinstance(result, Exception):
                log_warning(f"Weather lookup failed for {city}, {country}.", details=str(result))
                self.weather_label.setText(f"Current weather unavailable\n{city}, {country}")
                return

            feels_like = (
                f" · Feels like {result['feels_like']}{result['unit']}"
                if result["feels_like"] is not None else ""
            )
            self.weather_label.setText(
                f"{result['icon']} {result['temperature']}{result['unit']} · "
                f"{result['description']}{feels_like}\n"
                f"{result['city']}, {result['country']}"
            )

        self.run_async(
            lambda: fetch_current_weather(city, country, temperature_unit),
            update_weather,
        )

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
        """Open the Control Centre from the global shortcut when the shell is in the background, or toggle an already open overlay."""
        overlay = getattr(self, "control_centre_overlay", None)
        overlay_is_open = overlay is not None and overlay.isVisible()
        if (
            QApplication.applicationState() != Qt.ApplicationState.ApplicationActive
            or overlay_is_open
        ):
            self.show_control_centre()

    def show_control_centre(self):
        """Toggle the Control Centre overlay: close it if open, otherwise create and open it."""
        overlay = getattr(self, "control_centre_overlay", None)
        if overlay is not None and overlay.isVisible():
            overlay.reject()
            return
        overlay = ControlCentreOverlay(self)
        self.control_centre_overlay = overlay
        overlay.finished.connect(
            lambda _result, dialog=overlay: setattr(self, "control_centre_overlay", None)
            if getattr(self, "control_centre_overlay", None) is dialog else None
        )
        overlay.open()

    def show_quick_settings(self):
        """Open the Quick Settings keycards from the Home gear button."""
        if getattr(self, "is_animating", False):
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

    def animate_home_transition(self, *_args):
        """Fade in the newly selected home tab when animations are enabled."""
        if not self.animations_enabled() or not hasattr(self, "home_tabs"):
            return
        page = self.home_tabs.currentWidget()
        if page is None or not page.isVisible() or page.graphicsEffect() is not None:
            return
        effect = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(effect)
        effect.setOpacity(0.0)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(220)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(lambda target=page: target.setGraphicsEffect(None))
        animation.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)

    def apply_accessibility_settings(self):
        """Apply accessibility settings: text scaling, the optional high-contrast
        palette, the Control Centre button visibility and dependent styles.
        """
        self.apply_button_style()
        if hasattr(self, "control_centre_btn"):
            self.control_centre_btn.setVisible(
                self.config.get("_show_control_centre_button", False)
            )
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

    def init_video_background(self):
        """Open the configured background video with OpenCV and start the frame timer, falling back to a static background on failure."""
        if hasattr(self, 'video_timer') and self.video_timer.isActive():
            self.video_timer.stop()
        if self.cap:
            self.cap.release()
        self.background_video_active = False

        video_path = Path(self.config.get("_background_path", str(DEFAULT_VIDEO_PATH)))
        if not modules.is_active(self.config, "background_video") or cv2 is None:
            if cv2 is None and modules.is_enabled(self.config, "background_video"):
                log_warning("OpenCV is not installed; the background video is off.")
            self.bg_label.clear()
        elif video_path.exists():
            self.cap = cv2.VideoCapture(str(video_path))
            if self.cap.isOpened():
                self.background_video_active = True
                log_info(f"Background video opened successfully: {video_path}")
                self.video_timer = QTimer(self)
                self.video_timer.timeout.connect(self.update_video_frame)
                self.video_timer.start(33)
            else:
                log_error(f"Failed to open background video file (codec or format error): {video_path}")
        else:
            log_warning(f"Background video file not found at: {video_path}")
        self.update_content_background()

    def update_content_background(self):
        """Use a translucent content overlay while the background video plays, or a solid colour otherwise."""
        if not hasattr(self, "content_widget"):
            return
        background_color = (
            "rgba(20, 20, 20, 160)"
            if self.background_video_active else "#141414"
        )
        self.content_widget.setStyleSheet(
            load_stylesheet(
                theme_color=self.get_theme_color(),
                border_radius=self.get_border_radius(),
                background_color=background_color,
            )
        )
        self.content_widget.update()

    def update_video_frame(self):
        """Read the next video frame, loop at the end, and paint it as the scaled background image."""
        if cv2 is not None and self.cap and self.cap.isOpened():
            ret, frame = self.cap.read()
            if not ret:
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ret, frame = self.cap.read()
            if ret:
                if not self.background_video_active:
                    self.background_video_active = True
                    self.update_content_background()
                if self.width() > 0 and self.height() > 0:
                    frame = cv2.resize(frame, (self.width(), self.height()))

                frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                h, w, ch = frame.shape
                qt_image = QImage(frame.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
                self.bg_label.setPixmap(QPixmap.fromImage(qt_image))
            elif self.background_video_active:
                self.background_video_active = False
                self.update_content_background()

    def resizeEvent(self, event):
        """Keep the background and content layers sized to the window and refresh tile geometries."""
        super().resizeEvent(event)
        if hasattr(self, 'bg_label'):
            self.bg_label.setGeometry(self.rect())
        if hasattr(self, 'content_widget'):
            self.content_widget.setGeometry(self.rect())
        QTimer.singleShot(50, self.refresh_button_geometries)

    def refresh_button_geometries(self):
        """Record each application tile's geometry so hover animations restore it correctly."""
        for i in range(self.apps_layout.count()):
            item = self.apps_layout.itemAt(i)
            if item and item.widget():
                btn = item.widget()
                if isinstance(btn, AnimatedShellButton):
                    btn.set_original_geometry(btn.geometry())

    def change_home_page(self, direction):
        """Flip to the adjacent page of application tiles, optionally sliding between snapshots of the old and new pages."""
        pages = home_application_pages(self.config)
        if len(pages) < 2:
            return False
        animate = (
            self.animations_enabled()
            and self.config.get("_home_page_animation", True)
            and self.apps_container.isVisible()
        )
        if self._home_page_slide_group is not None:
            self._home_page_slide_group.stop()
            self._home_page_slide_group.deleteLater()
            self._home_page_slide_group = None
        if self._home_page_slide_overlay is not None:
            self._home_page_slide_overlay.hide()
            self._home_page_slide_overlay.deleteLater()
            self._home_page_slide_overlay = None
        previous = self.apps_container.grab() if animate else None
        self._home_page_index = (self._home_page_index + direction) % len(pages)
        self.refresh_applications_view(animate=False)
        if direction < 0 and self.apps_layout.count():
            self.apps_layout.itemAt(self.apps_layout.count() - 1).widget().setFocus()
        if previous is not None and not previous.isNull():
            self.apps_layout.activate()
            self._animate_home_page_slide(previous, direction)
        return True

    def _animate_home_page_slide(self, previous, direction):
        """Slide snapshots of the previous and current tile pages across a temporary overlay to animate the page change."""
        size = self.apps_container.size()
        if size.width() <= 0 or size.height() <= 0:
            return
        current = self.apps_container.grab()
        if current.isNull():
            return
        overlay = QWidget(self.home_tab)
        overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        overlay.setGeometry(QRect(self.apps_container.mapTo(self.home_tab, QPoint(0, 0)), size))
        old_image = QLabel(overlay)
        old_image.setPixmap(previous)
        old_image.resize(size)
        new_image = QLabel(overlay)
        new_image.setPixmap(current)
        new_image.resize(size)
        new_image.move(direction * size.width(), 0)
        overlay.show()
        overlay.raise_()
        duration = self.config.get("_home_page_animation_ms", 220)
        if not isinstance(duration, int) or isinstance(duration, bool) or not 100 <= duration <= 1000:
            log_warning(f"Invalid Home page animation duration {duration!r}; using 220 ms.")
            duration = 220
        group = QParallelAnimationGroup(self)
        for label, start, end in (
            (old_image, QPoint(0, 0), QPoint(-direction * size.width(), 0)),
            (new_image, QPoint(direction * size.width(), 0), QPoint(0, 0)),
        ):
            animation = QPropertyAnimation(label, b"pos", group)
            animation.setDuration(duration)
            animation.setStartValue(start)
            animation.setEndValue(end)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            group.addAnimation(animation)
        self._home_page_slide_group = group
        self._home_page_slide_overlay = overlay

        def finish():
            """Dispose of the slide overlay and animation group once the slide ends."""
            overlay.deleteLater()
            group.deleteLater()
            self._home_page_slide_group = None
            self._home_page_slide_overlay = None

        group.finished.connect(finish)
        group.start()

    def refresh_applications_view(self, animate=True):
        """Rebuild the application tiles for the active home page and profile, applying current theme, shape and animation settings."""
        while self.apps_layout.count():
            item = self.apps_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        theme_color = self.get_theme_color()
        border_radius = self.get_border_radius()
        enable_anim = self.animations_enabled()
        enable_glitch = self.config.get("_enable_glitch", False)
        self.update_settings_button_style()

        first_app_btn = None

        pages = home_application_pages(self.config)
        self._home_page_index = min(self._home_page_index, len(pages) - 1)
        self.home_page_label.setText(f"Page {self._home_page_index + 1} / {len(pages)}")
        self.home_page_label.setVisible(len(pages) > 1)
        for name in pages[self._home_page_index]:
            data = self.config[name]

            btn = AnimatedShellButton(self, enable_animations=enable_anim, enable_glitch=enable_glitch, theme_color=theme_color)
            btn.setText(name)

            icon_path = data.get("icon_path", "")
            if icon_path and Path(icon_path).exists():
                btn.setIcon(QIcon(icon_path))
            else:
                btn.setIcon(QIcon())

            btn.setIconSize(QSize(115, 115))
            btn.setObjectName("applicationTile")
            btn.setStyleSheet(
                load_stylesheet(theme_color=theme_color, border_radius=border_radius)
            )

            btn.clicked.connect(lambda checked, b=btn, app_data=data: b.play_click_animation(lambda: self.launch_app(app_data)))
            self.apps_layout.addWidget(btn)

            if first_app_btn is None:
                first_app_btn = btn

        if first_app_btn is not None:
            first_app_btn.setFocus()

        QTimer.singleShot(100, self.refresh_button_geometries)
        if animate and self.home_tabs.currentWidget() is self.home_tab and self.home_page.isVisible():
            QTimer.singleShot(0, self.animate_home_transition)

    def launch_app(self, data):
        """Validate and launch the configured application or website shortcut:
        resolve the executable, prepare Firefox/website arguments, manage the
        AntiMicroX profile and controller input, then track the spawned process
        and put the shell to sleep until it exits.
        """
        executable = data.get("command", "").strip()
        arguments_str = data.get("arguments", "").strip()

        if not executable:
            log_warning("Launch cancelled: No executable or command specified for application.")
            self.show_error_overlay("Missing Executable", "No executable or command is configured for this application.")
            return

        if Path(executable).is_absolute() or "/" in executable or "\\" in executable:
            if not Path(executable).exists():
                log_error(f"Application launch failed: Executable file not found on disk at '{executable}'")
                self.show_error_overlay("Application Not Found", f"The executable could not be found:\n{executable}")
                return
        else:
            if shutil.which(executable) is None:
                log_error(f"Application launch failed: Command '{executable}' not found in system PATH or as executable file.")
                self.show_error_overlay("Command Not Found", f"The command could not be found:\n{executable}")
                return

        executable_name = Path(executable).name.lower()
        is_website = data.get("type") == "website"
        website_display_mode = data.get("website_display_mode", "kiosk")
        try:
            arguments = shlex.split(arguments_str)
            if is_website and "website_display_mode" in data:
                url = data.get("website_url", "").strip()
                if not url:
                    raise ValueError("The website shortcut has no URL.")
                mode_arguments = website_arguments(website_display_mode, url)
                arguments = [
                    argument for argument in arguments
                    if argument not in ("--kiosk", "-kiosk", "--start-maximized", "-start-maximized")
                    and argument != url
                ]
                arguments.extend(mode_arguments)
                if (
                    website_display_mode in ("maximized", "fullscreen")
                    and executable_name not in ("firefox", "firefox-esr")
                ):
                    raise ValueError("This display mode requires Firefox.")
                if website_display_mode == "fullscreen":
                    available, message = WindowActivationManager.fullscreen_available()
                    if not available:
                        raise ValueError(message)
        except ValueError as error:
            log_error(f"Invalid website or application launch settings: {error}")
            self.show_error_overlay("Launch Settings Error", str(error))
            return
        manage_antimicrox = data.get("manage_antimicrox", False)
        profile_path = data.get("profile", "")
        is_firefox = executable_name in ("firefox", "firefox-esr")
        antimicrox_process = getattr(self, "antimicrox_process", None)
        if is_firefox and antimicrox_process is not None:
            try:
                if antimicrox_process.poll() is None:
                    antimicrox_process.terminate()
                    antimicrox_process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired) as error:
                log_error(f"Could not stop the shell-managed AntiMicroX profile: {error}")
                self.show_error_overlay(
                    "Controller Profile Error",
                    f"Could not stop the shell-managed AntiMicroX profile:\n{error}",
                )
                return
            self.antimicrox_process = None
        antimicrox_profile_active = bool(
            not is_firefox and manage_antimicrox and profile_path and Path(profile_path).exists()
        )
        use_virtual_controller = (
            not antimicrox_profile_active
            and executable_name not in ("moonlight", "moonlight-qt")
        )
        if is_firefox and manage_antimicrox and profile_path:
            log_info("Using Titans controller input instead of the configured AntiMicroX profile for Firefox.")
        if manage_antimicrox and not is_firefox:
            log_info("Managing AntiMicroX: Terminating existing antimicrox instances.")
            subprocess.run(["pkill", "-f", "antimicrox"])

            if profile_path and Path(profile_path).exists():
                log_info(f"Applying AntiMicroX profile: {profile_path}")
                self.antimicrox_process = subprocess.Popen([
                    "antimicrox",
                    "--profile", profile_path,
                    "--hidden",
                    "--eventgen", "uinput"
                ])
            elif profile_path:
                log_warning(f"AntiMicroX profile specified but not found on disk: {profile_path}")
                self.show_error_overlay(
                    "AntiMicroX Profile Not Found",
                    f"The specified AntiMicroX profile could not be found:\n{profile_path}"
                )

        cmd_list = [executable]
        if executable_name in ("firefox", "firefox-esr") and not is_website:
            arguments = [argument for argument in arguments if argument != "--kiosk"]

        url_index = next(
            (index for index, argument in enumerate(arguments) if argument.startswith(("http://", "https://"))),
            None
        )
        controller_close_enabled = data.get("controller_close_enabled", False)
        if (
            (is_website or controller_close_enabled)
            and executable_name in ("firefox", "firefox-esr")
            and url_index is not None
        ):
            if not any(
                argument in ("--new-window", "-new-window", "--new-tab", "-new-tab")
                for argument in arguments
            ):
                arguments.insert(url_index, "--new-window")

            arguments.extend(["--no-remote"])
            has_explicit_profile = any(
                argument in ("--profile", "-profile", "-P") or argument.startswith("--profile=")
                for argument in arguments
            )
            if has_explicit_profile:
                log_warning(
                    "Firefox URL launch uses an explicitly configured profile; "
                    "the shell cannot guarantee that Firefox will use an isolated profile."
                )
            else:
                firefox_profile = CONFIG_PATH.parent / "firefox-app-profile"
                try:
                    firefox_profile.mkdir(parents=True, exist_ok=True)
                except OSError as error:
                    log_error(f"Could not create the dedicated Firefox profile at {firefox_profile}: {error}")
                    self.show_error_overlay(
                        "Firefox Profile Error",
                        f"Could not create a dedicated Firefox profile:\n{error}"
                    )
                    return
                arguments[0:0] = ["--profile", str(firefox_profile)]
        cmd_list.extend(arguments)

        if use_virtual_controller:
            if not modules.is_enabled(self.config, "controller"):
                log_info("Controller support is turned off; not enabling the app cursor.")
            elif not self._controller_enabled:
                log_warning("External app cursor control requires pygame-ce.")
                self.show_error_overlay(
                    "Controller Unavailable",
                    "Install pygame-ce to control the cursor in a launched application.",
                )
            else:
                try:
                    self.browser_controller = BrowserController()
                except Exception as error:
                    log_error(f"Could not enable external app cursor control: {error}")
                    if is_wayland_session():
                        self.show_wayland_virtual_input_error(
                            f"External app cursor control requires python-evdev and write access to /dev/uinput:\n{error}"
                        )
                    else:
                        self.show_error_overlay(
                            "Controller Unavailable",
                            "External app cursor control requires python-evdev and write access "
                            f"to /dev/uinput:\n{error}"
                        )

        try:
            log_info(f"Spawning application process: {' '.join(cmd_list)}")
            app_id = "home-" + hashlib.sha256(shlex.join(cmd_list).encode("utf-8")).hexdigest()
            app_name = next(
                (name for name, shortcut in self.config.items() if not name.startswith("_") and shortcut == data),
                Path(executable).name,
            )
            success, message, _pid = self.app_manager.launch_app(
                app_id, app_name, cmd_list, environment=proxy_environment(self.config),
            )
            if not success:
                raise RuntimeError(message)
            proc = self.app_manager.get_app_process(app_id)
            if proc is None:
                raise RuntimeError("The launched application has no tracked process.")
            self.active_app_process = proc
            self.active_app_id = app_id
            self.active_app_controller_close_enabled = controller_close_enabled
            self.active_app_is_firefox = is_firefox
            log_info(f"Application '{executable}' running (PID: {proc.pid})")
        except Exception as e:
            if self.browser_controller:
                self.browser_controller.close()
                self.browser_controller = None
            log_critical(f"Failed to execute process '{executable}': {e}", details=str(e))
            self.show_error_overlay("Launch Failed", f"Could not launch {executable}:\n{e}")
            return

        self.enter_sleep_state()
        if is_website and website_display_mode == "fullscreen":
            def fullscreen_finished(result):
                """Report a failure to put the launched website into fullscreen, if that app is still the active one."""
                if self.active_app_process is not proc:
                    return
                if isinstance(result, Exception):
                    success, message = False, str(result)
                else:
                    success, message = result
                if not success:
                    log_error(f"Website fullscreen failed: {message}")
                    self.show_error_overlay("Website Fullscreen Failed", message)

            self.run_async(
                lambda: WindowActivationManager().fullscreen(proc.pid),
                fullscreen_finished,
            )
        if self.browser_controller and hasattr(self, "controller_thread"):
            self.controller_thread.set_browser_pointer_enabled(True)
        elif hasattr(self, "controller_thread") and not controller_close_enabled:
            # The app reads the controller itself (Moonlight, games): close the
            # shell's handle so inputs are not seen twice while it runs.
            self.controller_thread.set_controllers_released(True)

        def wait_and_restore():
            """Block on a worker thread until the application exits, then signal the shell to restore itself."""
            proc.wait()
            log_info(f"Application '{executable}' process exited with returncode {proc.returncode}")
            self.app_finished_signal.emit()

        threading.Thread(target=wait_and_restore, daemon=True).start()

    def stop_managed_antimicrox(self):
        """Stop the AntiMicroX profile the shell started for the last app, so its
        key mappings do not keep driving the shell's own interface."""
        process = getattr(self, "antimicrox_process", None)
        self.antimicrox_process = None
        if process is None or process.poll() is not None:
            return
        try:
            process.terminate()
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        except OSError as error:
            log_error(f"Could not stop the shell-managed AntiMicroX profile: {error}")

    def enter_sleep_state(self):
        """Hide the shell and stop its timers and video while an application runs."""
        log_info("Putting shell to sleep while the application is running.")
        self.shell_sleeping = True
        if hasattr(self, "clock_timer"):
            self.clock_timer.stop()
        if hasattr(self, "video_timer"):
            self.video_timer.stop()
        if self.cap:
            self.cap.release()
            self.cap = None
        self.hide()

    def on_app_finished(self):
        """Restore the shell after the running application exits: reset controller
        and browser input state, restart the clock and video, and surface any
        pointer errors or a pending update restart prompt.
        """
        log_info("Restoring shell interface after application exit.")
        if getattr(self, "active_app_id", None) is not None:
            self.app_manager.check_app_health(self.active_app_id)
            self.app_switcher_widget.update_app_display()
        if hasattr(self, "controller_back_hold_timer"):
            self.cancel_controller_back_hold()
        if self.shortcut_keyboard is not None:
            self.shortcut_keyboard.reject()
        if hasattr(self, "controller_thread"):
            self.controller_thread.set_browser_pointer_enabled(False)
            self.controller_thread.set_controllers_released(False)
        if self.browser_controller:
            self.browser_controller.close()
            self.browser_controller = None
        self.stop_managed_antimicrox()
        self.active_app_process = None
        self.active_app_id = None
        self.active_app_controller_close_enabled = False
        self.active_app_is_firefox = False
        self.shell_sleeping = False
        self.controller_back_suppressed_until = time.monotonic() + 1.0
        self.showFullScreen()
        if getattr(self, "kde_connect_watcher", None) is not None:
            self.kde_connect_watcher.check()
        if getattr(self, "_shell_update_restart_pending", False):
            QTimer.singleShot(0, self.prompt_restart_after_update)
        if hasattr(self, "clock_timer"):
            self.clock_timer.start(1000)
        self.update_clock_display()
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

        self.animate_transition_to_settings()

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

        self.animate_transition_to_home()

    def animate_transition_to_settings(self):
        """Animate home-to-settings: shrink and fade snapshots of the home widgets
        into the corner, then expand a snapshot of the settings page to full size.
        """
        self.is_animating = True

        home_widgets = []
        if hasattr(self, 'title_label') and self.title_label.isVisible():
            home_widgets.append(self.title_label)
        if hasattr(self, 'power_btn') and self.power_btn.isVisible():
            home_widgets.append(self.power_btn)
        if hasattr(self, 'battery_indicator') and self.battery_indicator.isVisible():
            home_widgets.append(self.battery_indicator)

        if hasattr(self, 'apps_layout'):
            for i in range(self.apps_layout.count()):
                item = self.apps_layout.itemAt(i)
                if item and item.widget() and item.widget().isVisible():
                    home_widgets.append(item.widget())

        if hasattr(self, 'clock_label') and self.clock_label.isVisible():
            home_widgets.append(self.clock_label)
        if hasattr(self, 'weather_label') and self.weather_label.isVisible():
            home_widgets.append(self.weather_label)
        if hasattr(self, 'cast_label') and self.cast_label.isVisible():
            home_widgets.append(self.cast_label)
        if hasattr(self, 'config_btn') and self.config_btn.isVisible():
            home_widgets.append(self.config_btn)

        proxies = []
        target_corner = QRect(0, self.content_widget.height(), 0, 0)
        disintegrate_group = QParallelAnimationGroup(self)

        for w in home_widgets:
            pixmap = QPixmap(w.size())
            pixmap.fill(Qt.GlobalColor.transparent)
            w.render(pixmap)
            if pixmap.isNull():
                pixmap = w.grab()

            global_pos = w.mapToGlobal(QPoint(0, 0))
            local_pos = self.content_widget.mapFromGlobal(global_pos)
            start_rect = QRect(local_pos.x(), local_pos.y(), w.width(), w.height())

            proxy = QLabel(self.content_widget)
            proxy.setObjectName("transitionProxy")
            proxy.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            proxy.setStyleSheet(load_stylesheet())
            proxy.setPixmap(pixmap)
            proxy.setScaledContents(True)
            proxy.setGeometry(start_rect)
            proxy.show()
            proxy.raise_()

            op_effect = QGraphicsOpacityEffect(proxy)
            proxy.setGraphicsEffect(op_effect)

            proxies.append(proxy)

            anim_geom = QPropertyAnimation(proxy, b"geometry")
            anim_geom.setDuration(330)
            anim_geom.setStartValue(start_rect)
            anim_geom.setEndValue(target_corner)
            anim_geom.setEasingCurve(QEasingCurve.Type.InCubic)

            anim_op = QPropertyAnimation(op_effect, b"opacity")
            anim_op.setDuration(330)
            anim_op.setStartValue(1.0)
            anim_op.setEndValue(0.0)

            disintegrate_group.addAnimation(anim_geom)
            disintegrate_group.addAnimation(anim_op)

        self.stacked_widget.setVisible(False)
        self.build_settings_view(self.config.get("_advanced_mode", False))

        def on_disintegrate_done():
            """Dispose of the home widget proxies, then start expanding the settings snapshot."""
            for p in proxies:
                p.hide()
                p.clear()
                p.deleteLater()

            def start_expand_settings():
                """Grow a rendered snapshot of the settings page from the corner to full size."""
                corner_rect = QRect(0, self.content_widget.height(), 0, 0)
                full_rect = QRect(0, 0, self.content_widget.width(), self.content_widget.height())

                self.stacked_widget.setCurrentWidget(self.settings_page)
                self.settings_page.resize(self.content_widget.size())
                self.settings_page.ensurePolished()

                settings_pixmap = QPixmap(self.content_widget.size())
                settings_pixmap.fill(Qt.GlobalColor.transparent)
                self.settings_page.render(settings_pixmap)

                if settings_pixmap.isNull() or settings_pixmap.width() == 0:
                    settings_pixmap = self.settings_page.grab()

                settings_proxy = QLabel(self.content_widget)
                settings_proxy.setObjectName("transitionProxy")
                settings_proxy.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
                settings_proxy.setStyleSheet(load_stylesheet())
                settings_proxy.setPixmap(settings_pixmap)
                settings_proxy.setScaledContents(True)
                settings_proxy.setGeometry(corner_rect)
                settings_proxy.show()
                settings_proxy.raise_()

                settings_op = QGraphicsOpacityEffect(settings_proxy)
                settings_proxy.setGraphicsEffect(settings_op)
                settings_op.setOpacity(0.0)

                expand_group = QParallelAnimationGroup(self)

                anim_s_geom = QPropertyAnimation(settings_proxy, b"geometry")
                anim_s_geom.setDuration(360)
                anim_s_geom.setStartValue(corner_rect)
                anim_s_geom.setEndValue(full_rect)
                anim_s_geom.setEasingCurve(QEasingCurve.Type.OutCubic)

                anim_s_op = QPropertyAnimation(settings_op, b"opacity")
                anim_s_op.setDuration(360)
                anim_s_op.setStartValue(0.0)
                anim_s_op.setEndValue(1.0)

                expand_group.addAnimation(anim_s_geom)
                expand_group.addAnimation(anim_s_op)

                def on_expand_done():
                    """Show the real settings page, remove the snapshot proxy and restore focus."""
                    self.stacked_widget.setVisible(True)
                    self.settings_page.show()
                    settings_proxy.hide()
                    settings_proxy.clear()
                    settings_proxy.deleteLater()
                    self.is_animating = False
                    self.update()
                    self.stacked_widget.update()
                    if hasattr(self, 'current_settings_widget') and hasattr(self.current_settings_widget, 'focus_current_menu_item'):
                        self.current_settings_widget.focus_current_menu_item()
                    elif hasattr(self, 'back_btn'):
                        self.back_btn.setFocus()

                expand_group.finished.connect(on_expand_done)
                self._active_anim = expand_group
                expand_group.start()

            start_expand_settings()

        disintegrate_group.finished.connect(on_disintegrate_done)
        self._active_anim = disintegrate_group
        disintegrate_group.start()

    def animate_transition_to_home(self):
        """Animate settings-to-home: collapse and fade a snapshot of the settings
        page, then grow a snapshot of the rebuilt home page back to full size.
        """
        self.is_animating = True

        full_rect = QRect(0, 0, self.content_widget.width(), self.content_widget.height())
        corner_rect = QRect(0, self.content_widget.height(), 0, 0)

        settings_pixmap = QPixmap(self.content_widget.size())
        settings_pixmap.fill(Qt.GlobalColor.transparent)
        self.settings_page.render(settings_pixmap)
        if settings_pixmap.isNull():
            settings_pixmap = self.settings_page.grab()

        settings_proxy = QLabel(self.content_widget)
        settings_proxy.setObjectName("transitionProxy")
        settings_proxy.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        settings_proxy.setStyleSheet(load_stylesheet())
        settings_proxy.setPixmap(settings_pixmap)
        settings_proxy.setScaledContents(True)
        settings_proxy.setGeometry(full_rect)
        settings_proxy.show()
        settings_proxy.raise_()

        self.stacked_widget.setVisible(False)

        settings_op = QGraphicsOpacityEffect(settings_proxy)
        settings_proxy.setGraphicsEffect(settings_op)

        collapse_group = QParallelAnimationGroup(self)

        anim_s_geom = QPropertyAnimation(settings_proxy, b"geometry")
        anim_s_geom.setDuration(290)
        anim_s_geom.setStartValue(full_rect)
        anim_s_geom.setEndValue(corner_rect)
        anim_s_geom.setEasingCurve(QEasingCurve.Type.InCubic)

        anim_s_op = QPropertyAnimation(settings_op, b"opacity")
        anim_s_op.setDuration(290)
        anim_s_op.setStartValue(1.0)
        anim_s_op.setEndValue(0.0)

        collapse_group.addAnimation(anim_s_geom)
        collapse_group.addAnimation(anim_s_op)

        def on_collapse_done():
            """Dispose of the settings snapshot proxy, then start restoring the home page."""
            settings_proxy.hide()
            settings_proxy.clear()
            settings_proxy.deleteLater()

            def start_restore_home():
                """Rebuild the home page and grow its rendered snapshot from the corner to full size."""
                self.refresh_applications_view()
                self.stacked_widget.setCurrentWidget(self.home_page)
                self.home_page.resize(self.content_widget.size())
                self.home_page.ensurePolished()

                home_pixmap = QPixmap(self.content_widget.size())
                home_pixmap.fill(Qt.GlobalColor.transparent)
                self.home_page.render(home_pixmap)

                if home_pixmap.isNull() or home_pixmap.width() == 0:
                    home_pixmap = self.home_page.grab()

                home_proxy = QLabel(self.content_widget)
                home_proxy.setObjectName("transitionProxy")
                home_proxy.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
                home_proxy.setStyleSheet(load_stylesheet())
                home_proxy.setPixmap(home_pixmap)
                home_proxy.setScaledContents(True)
                home_proxy.setGeometry(corner_rect)
                home_proxy.show()
                home_proxy.raise_()

                home_op = QGraphicsOpacityEffect(home_proxy)
                home_proxy.setGraphicsEffect(home_op)
                home_op.setOpacity(0.0)

                restore_group = QParallelAnimationGroup(self)

                anim_geom = QPropertyAnimation(home_proxy, b"geometry")
                anim_geom.setDuration(340)
                anim_geom.setStartValue(corner_rect)
                anim_geom.setEndValue(full_rect)
                anim_geom.setEasingCurve(QEasingCurve.Type.OutCubic)

                anim_op = QPropertyAnimation(home_op, b"opacity")
                anim_op.setDuration(340)
                anim_op.setStartValue(0.0)
                anim_op.setEndValue(1.0)

                restore_group.addAnimation(anim_geom)
                restore_group.addAnimation(anim_op)

                def on_restore_done():
                    """Show the real home page, remove the snapshot proxy and finish the animation."""
                    self.stacked_widget.setVisible(True)
                    self.home_page.show()
                    home_proxy.hide()
                    home_proxy.clear()
                    home_proxy.deleteLater()
                    self.is_animating = False
                    self.update()
                    self.stacked_widget.update()

                restore_group.finished.connect(on_restore_done)
                self._active_anim = restore_group
                restore_group.start()

            start_restore_home()

        collapse_group.finished.connect(on_collapse_done)
        self._active_anim = collapse_group
        collapse_group.start()

    def open_configurator(self):
        """Open the settings view."""
        self.show_settings_page()

    def activate_managed_app(self, app_id):
        """Raise a managed app window through the available compositor."""
        app_info = self.app_switcher_widget.app_manager.get_app_info(app_id)
        if app_info is None or app_info.pid is None:
            self.show_error_overlay("App Unavailable", "The selected application is not running.")
            return
        success, message = WindowActivationManager().activate(app_info.pid)
        if not success:
            log_error(f"Could not switch to managed app {app_id}: {message}")
            self.show_error_overlay("App Switch Failed", message)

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
            if requested_section in ("ntp", "users", "modules"):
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

def main(startup_screen=None):
    """Run Titans Shell: create the application and main window, dismiss the
    loading screen once the controller is ready (or after a timeout), and
    re-execute the shell when a restart was requested.
    """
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
