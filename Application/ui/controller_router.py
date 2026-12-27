import time

from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox, QPushButton, QToolButton

from Application.core import controller_inputs
from Application.core.controller import map_raw_input
from Application.ui.Settings.DebugLogging import log_info
from Application.ui.controller_navigation import (
    handle_focused_widget_input,
    handle_home_navigation,
    handle_modal_input,
    handle_popup_input,
    handle_settings_navigation,
)
from Application.ui.dialogs.on_screen_keyboard import OnScreenKeyboard
from Application.ui.dialogs.themed_message_box import ThemedMessageBox
from Application.ui.widgets.animated_button import AnimatedShellButton


# After a button was assigned, letting go of it must not do anything yet.
AFTER_CAPTURE_SECONDS = 0.4


class ControllerRouter(QObject):
    """Decides what each controller input does: in the shell, in a dialog or in a running app."""

    def __init__(self, shell):
        """Prepare for the given shell window."""
        super().__init__(shell)
        self.shell = shell
        self.controller_back_suppressed_until = 0.0
        self.controller_back_hold = None
        self.controller_back_hold_timer = QTimer(self)
        self.controller_back_hold_timer.setSingleShot(True)
        self.controller_back_hold_timer.timeout.connect(shell.app_launcher.close_active_app_on_back_hold)
        self.capture_ended = float("-inf")

    def apply_settings(self):
        """Use the buttons and the controller settings as they are now, also in the polling thread."""
        config = self.shell.config
        self.controller_back_hold_timer.setInterval(controller_inputs.BACK_HOLD_TIME.read(config))
        controller_inputs.set_active(self.shell.controller_bindings)
        thread = getattr(self.shell, "controller_thread", None)
        if thread is not None:
            thread.configure(
                chords=controller_inputs.inputs_for("keyboard"),
                stick=(
                    controller_inputs.STICK_DISTANCE.read(config) / 100,
                    controller_inputs.REPEAT_DELAY.read(config) / 1000,
                    controller_inputs.REPEAT_INTERVAL.read(config) / 1000,
                ),
            )

    def end_capture(self):
        """Let the controller work again after Settings assigned a button."""
        self.shell.controller_capture_active = False
        self.capture_ended = time.monotonic()

    def capturing(self):
        """True while Settings waits for a button, and just after it got one."""
        return self.shell.controller_capture_active or time.monotonic() - self.capture_ended < AFTER_CAPTURE_SECONDS

    def handle_controller_input(self, input_name):
        """Central controller dispatch: translate raw input into an action and route
        it to the on-screen keyboard, a sleeping shell's external app controls,
        dialogs, menus, settings or home navigation, in priority order.
        """
        if self.capturing():
            return
        action = map_raw_input(input_name, self.shell.controller_bindings)
        if action in ("keyboard", "keyboard_delete"):
            action = None  # These only work on the on-screen keyboard, see below.
        if self.shell.shortcut_keyboard_error is not None:
            if action in ("select", "back"):
                self.shell.shortcut_keyboard_error.accept()
            return
        if self.shell.shortcut_keyboard is not None:
            if action:
                self.shell.shortcut_keyboard.handle_controller_action(action)
            return
        if not self.shell.shell_sleeping and not self.shell.isHidden() and QApplication.activeWindow() is None:
            return
        overlay = getattr(self.shell, "control_centre_overlay", None)
        if self.shell.shell_sleeping and overlay is not None and overlay.isVisible():
            if action == "control_centre":
                self.shell.show_control_centre()
            elif action:
                overlay.handle_controller_action(action)
            return
        if self.shell.shell_sleeping and action == "control_centre":
            self.shell.show_control_centre()
            return
        if self.shell.shell_sleeping or self.shell.isHidden():
            if (
                action == "close_app"
                and self.shell.active_app_controller_close_enabled
                and self.shell.active_app_process is not None
            ):
                if self.shell.active_app_process.poll() is None:
                    log_info("Closing the launched application from controller close-app input.")
                    self.shell.app_launcher.terminate_active_app()
            elif action and self.shell.browser_controller:
                try:
                    if action == "back" and getattr(self.shell, "active_app_is_firefox", False):
                        self.shell.browser_controller.browser_back()
                    else:
                        self.shell.browser_controller.handle_action(action)
                except OSError as error:
                    self.shell.disable_browser_controller(error)
            return
        if action == "control_centre":
            active_modal = QApplication.activeModalWidget()
            if active_modal is None or active_modal is getattr(self.shell, "control_centre_overlay", None):
                self.shell.show_control_centre()
            return
        if action == "back" and time.monotonic() < self.controller_back_suppressed_until:
            return
        if self.shell.power_actions.handle_power_menu_input(action):
            return
        if handle_popup_input(action, ignore=self.shell.power_menu):
            return
        if handle_modal_input(action):
            return
        if self.handle_confirmation_dialog_input(action):
            return
        if action and self.shell.stacked_widget.currentWidget() == self.shell.settings_page:
            settings_widget = getattr(self.shell, "current_settings_widget", None)
            if hasattr(settings_widget, "nav_buttons") and handle_settings_navigation(settings_widget, action):
                return
        if action and self.shell.stacked_widget.currentWidget() == self.shell.home_page:
            if handle_home_navigation(self.shell, action):
                return
        if action and handle_focused_widget_input(action):
            return
        if action in ("right", "down"):
            self.shell.focusNextChild()
        elif action in ("left", "up"):
            self.shell.focusPreviousChild()
        elif action in ("previous_tab", "next_tab"):
            settings_widget = getattr(self.shell, "current_settings_widget", None)
            direction = -1 if action == "previous_tab" else 1
            if self.shell.stacked_widget.currentWidget() == self.shell.settings_page and hasattr(settings_widget, "navigate_embedded_tabs"):
                settings_widget.navigate_embedded_tabs(direction)

            elif self.shell.stacked_widget.currentWidget() == self.shell.home_page and self.shell.applications_module_enabled():
                self.shell.home_tabs.setCurrentIndex((self.shell.home_tabs.currentIndex() + direction) % self.shell.home_tabs.count())
        elif action == "select":
            focused = QApplication.focusWidget()
            if isinstance(focused, (QPushButton, QToolButton, AnimatedShellButton)):
                focused.click()
        elif action == "back":
            modal_dialog = QApplication.activeModalWidget()
            if modal_dialog:
                modal_dialog.reject()
            elif hasattr(self.shell, 'stacked_widget') and self.shell.stacked_widget.currentWidget() == self.shell.settings_page:
                self.shell.show_home_page()
            else:
                self.shell.exit_shell()

    def handle_mapped_controller_input(self, input_name, is_x):
        """Route mapped controller input: wake the screensaver first, let the
        delete button (X, also where SDL numbers it differently) act as backspace
        on an open on-screen keyboard, then dispatch the input to the main
        controller handler.
        """
        screensaver = getattr(self.shell, "screensaver", None)
        if screensaver is not None and screensaver.activity():
            return
        bindings = self.shell.controller_bindings
        delete = map_raw_input("button:2" if is_x else input_name, bindings) == "keyboard_delete"
        if not self.capturing() and delete and self.shell.shortcut_keyboard_error is None:
            keyboard = self.shell.shortcut_keyboard
            if keyboard is None:
                modal = QApplication.activeModalWidget()
                keyboard = modal if isinstance(modal, OnScreenKeyboard) else None
            if keyboard is not None:
                keyboard.backspace()
                return
        self.handle_controller_input(input_name)

    def handle_controller_axis_repeat(self, input_name):
        """Treat repeated analogue-stick motion as up/down navigation while no binding capture is active."""
        if (
            not self.capturing()
            and map_raw_input(input_name, self.shell.controller_bindings) in ("up", "down")
        ):
            self.handle_controller_input(input_name)

    def handle_controller_button_pressed(self, instance_id, button):
        """Start the back-hold timer when Back is pressed while an application is
        running, so holding the button can close that application.
        """
        if (
            self.controller_back_hold is None
            and self.shell.config.get(controller_inputs.BACK_HOLD, True)
            and not self.shell.controller_capture_active
            and self.shell.shortcut_keyboard is None
            and self.shell.shortcut_keyboard_error is None
            and self.shell.shell_sleeping
            and self.shell.active_app_process is not None
            and self.shell.active_app_controller_close_enabled
            and map_raw_input(f"button:{button}", self.shell.controller_bindings) == "back"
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
