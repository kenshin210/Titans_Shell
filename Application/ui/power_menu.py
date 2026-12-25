import shlex
import subprocess
from pathlib import Path

from PyQt6.QtCore import QObject, QSize
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QDialog

from Application.ui.Settings.DebugLogging import log_error, log_info
from Application.ui.dialogs.themed_message_box import ThemedMessageBox


class PowerMenu(QObject):
    """What the power button and its menu do. The widgets themselves belong to the shell."""

    def __init__(self, shell):
        """Prepare for the given shell window."""
        super().__init__(shell)
        self.shell = shell

    def trigger_sleep(self):
        """Ask for confirmation, then run the configured system sleep command."""
        theme_color = self.shell.get_theme_color()
        dialog = ThemedMessageBox(
            self.shell,
            title="Sleep System",
            message="Are you sure you want to put the system to sleep?",
            theme_color=theme_color
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            sleep_cmd = self.shell.config.get("_sleep_command", "systemctl suspend")
            log_info(f"Executing system sleep command: '{sleep_cmd}'")
            try:
                subprocess.Popen(shlex.split(sleep_cmd))
            except Exception as e:
                log_error(f"Failed to execute sleep command '{sleep_cmd}': {e}", details=str(e))
                self.shell.show_error_overlay("Sleep Failed", f"Could not execute sleep command:\n{e}")

    def trigger_restart(self):
        """Ask for confirmation, then run the configured system restart command and close the shell."""
        theme_color = self.shell.get_theme_color()
        dialog = ThemedMessageBox(
            self.shell,
            title="Restart System",
            message="Are you sure you want to restart the system?",
            theme_color=theme_color
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            restart_cmd = self.shell.config.get("_restart_command", "systemctl reboot")
            log_info(f"Executing system restart command: '{restart_cmd}'")
            try:
                subprocess.Popen(shlex.split(restart_cmd))
                self.shell.close()
            except Exception as e:
                log_error(f"Failed to execute restart command '{restart_cmd}': {e}", details=str(e))
                self.shell.show_error_overlay("Restart Failed", f"Could not execute restart command:\n{e}")

    def trigger_shutdown(self):
        """Ask for confirmation, then run the configured system shutdown command and close the shell."""
        theme_color = self.shell.get_theme_color()
        dialog = ThemedMessageBox(
            self.shell,
            title="Shutdown System",
            message="Are you sure you want to shut down the system?",
            theme_color=theme_color
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            power_cmd = self.shell.config.get("_power_command", "systemctl poweroff")
            log_info(f"Executing system shutdown command: '{power_cmd}'")
            try:
                subprocess.Popen(shlex.split(power_cmd))
                self.shell.close()
            except Exception as e:
                log_error(f"Failed to execute power command '{power_cmd}': {e}", details=str(e))
                self.shell.show_error_overlay("Shutdown Failed", f"Could not execute power command:\n{e}")

    def handle_power_menu_input(self, action):
        """Navigate and activate entries of the open power menu with controller input."""
        if not self.shell.power_menu.isVisible():
            return False

        available_actions = [
            menu_action for menu_action in self.shell.power_menu.actions()
            if menu_action.isEnabled() and not menu_action.isSeparator()
        ]
        if not available_actions:
            return True

        if action in ("up", "left", "down", "right"):
            current_action = self.shell.power_menu.activeAction()
            current_index = available_actions.index(current_action) if current_action in available_actions else 0
            direction = -1 if action in ("up", "left") else 1
            next_index = (current_index + direction) % len(available_actions)
            self.shell.power_menu.setActiveAction(available_actions[next_index])
        elif action == "select":
            selected_action = self.shell.power_menu.activeAction()
            if selected_action in available_actions:
                self.shell.power_menu.close()
                selected_action.trigger()
        elif action == "back":
            self.shell.power_menu.close()
        return True

    def update_power_button_display(self):
        """Show the configured power icon on the power button, or a power glyph when none is set."""
        if not hasattr(self.shell, 'power_btn'):
            return
        power_icon_path = self.shell.config.get("_power_icon_path", "")
        if power_icon_path and Path(power_icon_path).exists():
            self.shell.power_btn.setText("")
            self.shell.power_btn.setIcon(QIcon(power_icon_path))
            self.shell.power_btn.setIconSize(QSize(32, 32))
        else:
            self.shell.power_btn.setIcon(QIcon())
            self.shell.power_btn.setText("⏻")
