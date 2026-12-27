import hashlib
import os
import shlex
import shutil
import signal
import subprocess
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from Application.core import controller_inputs, modules, performance
from Application.core.browser_controller import BrowserController, is_wayland_session
from Application.core.config import CONFIG_PATH
from Application.core.proxy import proxy_environment
from Application.core.website import website_arguments
from Application.core.window_activation import WindowActivationManager
from Application.ui.Settings.DebugLogging import log_critical, log_error, log_info, log_warning


class AppLauncher(QObject):
    """Starts applications for the shell and tidies up after they end.

    It never touches the window or a widget: MainApp does that when a signal asks
    for it. The state of the open app (active_app_process, browser_controller...)
    stays on the shell, where the controller and the keyboard read it.
    """

    failed = pyqtSignal(str, str)           # title and text of a message for the user
    cursor_failed = pyqtSignal(str)         # the app cursor does not work on Wayland
    started = pyqtSignal()                  # an app runs: hide the shell
    ended = pyqtSignal()                    # the app that ran is no longer there
    keyboard_unneeded = pyqtSignal()        # close the on-screen keyboard of the app
    control_centre_unneeded = pyqtSignal()  # close the Control Centre over the app
    restored = pyqtSignal()                 # everything is tidied up: show the shell

    def __init__(self, shell):
        """Prepare for the given shell window."""
        super().__init__(shell)
        self.shell = shell
        self.antimicrox_process = None

    def launch_app(self, data):
        """Validate and launch the configured application or website shortcut:
        resolve the executable, prepare Firefox/website arguments, manage the
        AntiMicroX profile and controller input, then track the spawned process
        and put the shell to sleep until it exits.
        """
        executable = data.get("command", "").strip()
        if not self._executable_found(executable):
            return
        executable_name = Path(executable).name.lower()
        is_website = data.get("type") == "website"
        website_display_mode = data.get("website_display_mode", "kiosk")
        arguments = self._launch_arguments(data, executable_name, is_website, website_display_mode)
        if arguments is None:
            return
        is_firefox = executable_name in ("firefox", "firefox-esr")
        if is_firefox and not self._stop_antimicrox_for_firefox():
            return
        antimicrox_profile_active = self._start_antimicrox(data, is_firefox)
        use_virtual_controller = (
            not antimicrox_profile_active
            and executable_name not in ("moonlight", "moonlight-qt")
        )

        cmd_list = [executable]
        if executable_name in ("firefox", "firefox-esr") and not is_website:
            arguments = [argument for argument in arguments if argument != "--kiosk"]
        controller_close_enabled = data.get("controller_close_enabled", False)
        if not self._isolate_firefox(arguments, executable_name, is_website or controller_close_enabled):
            return
        cmd_list.extend(arguments)

        if use_virtual_controller:
            self._enable_app_cursor()
        proc = self._start_process(data, executable, cmd_list, controller_close_enabled, is_firefox)
        if proc is None:
            return

        self.started.emit()
        if is_website and website_display_mode == "fullscreen":
            self._make_website_fullscreen(proc)
        self._hand_over_controller(controller_close_enabled)
        self._watch_process(proc, executable)

    def _executable_found(self, executable):
        """Return whether the command can be started; otherwise tell the user why not."""
        if not executable:
            log_warning("Launch cancelled: No executable or command specified for application.")
            self.failed.emit("Missing Executable", "No executable or command is configured for this application.")
            return False

        if Path(executable).is_absolute() or "/" in executable or "\\" in executable:
            if not Path(executable).exists():
                log_error(f"Application launch failed: Executable file not found on disk at '{executable}'")
                self.failed.emit("Application Not Found", f"The executable could not be found:\n{executable}")
                return False
        else:
            if shutil.which(executable) is None:
                log_error(f"Application launch failed: Command '{executable}' not found in system PATH or as executable file.")
                self.failed.emit("Command Not Found", f"The command could not be found:\n{executable}")
                return False
        return True

    def _launch_arguments(self, data, executable_name, is_website, website_display_mode):
        """Return the arguments as a list, with those of the website's display mode, or None when they are wrong."""
        arguments_str = data.get("arguments", "").strip()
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
            self.failed.emit("Launch Settings Error", str(error))
            return None
        return arguments

    def _stop_antimicrox_for_firefox(self):
        """Stop a profile the shell started earlier: Firefox uses Titans' own controller input."""
        antimicrox_process = getattr(self, "antimicrox_process", None)
        if antimicrox_process is not None:
            try:
                if antimicrox_process.poll() is None:
                    antimicrox_process.terminate()
                    antimicrox_process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired) as error:
                log_error(f"Could not stop the shell-managed AntiMicroX profile: {error}")
                self.failed.emit(
                    "Controller Profile Error",
                    f"Could not stop the shell-managed AntiMicroX profile:\n{error}",
                )
                return False
            self.antimicrox_process = None
        return True

    def _start_antimicrox(self, data, is_firefox):
        """Start the app's AntiMicroX profile when it has one; returns whether a profile is in use."""
        manage_antimicrox = data.get("manage_antimicrox", False)
        profile_path = data.get("profile", "")
        antimicrox_profile_active = bool(
            not is_firefox and manage_antimicrox and profile_path and Path(profile_path).exists()
        )
        if is_firefox and manage_antimicrox and profile_path:
            log_info("Using Titans controller input instead of the configured AntiMicroX profile for Firefox.")
        if manage_antimicrox and not is_firefox:
            log_info("Managing AntiMicroX: Terminating existing antimicrox instances.")
            subprocess.run(["pkill", "-f", "antimicrox"])

            if profile_path and Path(profile_path).exists():
                log_info(f"Applying AntiMicroX profile: {profile_path}")
                try:
                    self.antimicrox_process = subprocess.Popen([
                        "antimicrox",
                        "--profile", profile_path,
                        "--hidden",
                        "--eventgen", "uinput"
                    ])
                except OSError as error:  # Usually: AntiMicroX is not installed.
                    log_error(f"Could not start AntiMicroX: {error}")
                    self.failed.emit(
                        "AntiMicroX Unavailable",
                        "AntiMicroX could not be started. Check that it is installed.\n"
                        f"The application starts without its controller profile.\n\n{error}",
                    )
                    return False
            elif profile_path:
                log_warning(f"AntiMicroX profile specified but not found on disk: {profile_path}")
                self.failed.emit(
                    "AntiMicroX Profile Not Found",
                    f"The specified AntiMicroX profile could not be found:\n{profile_path}"
                )
        return antimicrox_profile_active

    def _isolate_firefox(self, arguments, executable_name, wanted):
        """Give Firefox a window and a profile of its own when it opens an address, so that its
        process ends with the window. Changes the arguments; returns False when that failed.
        """
        url_index = next(
            (index for index, argument in enumerate(arguments) if argument.startswith(("http://", "https://"))),
            None
        )
        if (
            wanted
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
                    self.failed.emit(
                        "Firefox Profile Error",
                        f"Could not create a dedicated Firefox profile:\n{error}"
                    )
                    return False
                arguments[0:0] = ["--profile", str(firefox_profile)]
        return True

    def _enable_app_cursor(self):
        """Let the controller move a cursor in the app, when the modules for it are on and work."""
        if not modules.is_enabled(self.shell.config, "app_cursor"):
            log_info("The in-app cursor module is turned off.")
        elif not modules.is_enabled(self.shell.config, "controller"):
            log_info("Controller support is turned off; not enabling the app cursor.")
        elif not self.shell._controller_enabled:
            log_warning("External app cursor control requires pygame-ce.")
            self.failed.emit(
                "Controller Unavailable",
                "Install pygame-ce to control the cursor in a launched application.",
            )
        else:
            try:
                self.shell.browser_controller = BrowserController()
                self.shell.browser_controller.dead_zone = (
                    controller_inputs.CURSOR_DEAD_ZONE.read(self.shell.config) / 100
                )
            except Exception as error:
                log_error(f"Could not enable external app cursor control: {error}")
                if is_wayland_session():
                    self.cursor_failed.emit(
                        f"External app cursor control requires python-evdev and write access to /dev/uinput:\n{error}"
                    )
                else:
                    self.failed.emit(
                        "Controller Unavailable",
                        "External app cursor control requires python-evdev and write access "
                        f"to /dev/uinput:\n{error}"
                    )

    def _start_process(self, data, executable, cmd_list, controller_close_enabled, is_firefox):
        """Start the application and remember it as the open one; returns its process, or None when that failed."""
        try:
            log_info(f"Spawning application process: {' '.join(cmd_list)}")
            app_id = "home-" + hashlib.sha256(shlex.join(cmd_list).encode("utf-8")).hexdigest()
            app_name = next(
                (name for name, shortcut in self.shell.config.items() if not name.startswith("_") and shortcut == data),
                Path(executable).name,
            )
            launch_command, fps_environment = performance.fps_launch(self.shell.config, cmd_list)
            success, message, _pid = self.shell.app_manager.launch_app(
                app_id, app_name, launch_command,
                environment={**(proxy_environment(self.shell.config) or {}), **fps_environment} or None,
            )
            if not success:
                raise RuntimeError(message)
            proc = self.shell.app_manager.get_app_process(app_id)
            if proc is None:
                raise RuntimeError("The launched application has no tracked process.")
            self.shell.active_app_process = proc
            self.shell.active_app_id = app_id
            self.shell.active_app_controller_close_enabled = controller_close_enabled
            self.shell.active_app_is_firefox = is_firefox
            self.shell._announced_overlay_conflict = None
            if self.shell.overlay_button_listener is not None:
                self.shell.overlay_button_listener.configure(app_reason=self.shell.overlay_button_app_reason())
            log_info(f"Application '{executable}' running (PID: {proc.pid})")
        except Exception as e:
            if self.shell.browser_controller:
                self.shell.browser_controller.close()
                self.shell.browser_controller = None
            self.stop_managed_antimicrox()
            log_critical(f"Failed to execute process '{executable}': {e}", details=str(e))
            self.failed.emit("Launch Failed", f"Could not launch {executable}:\n{e}")
            return None
        return proc

    def _make_website_fullscreen(self, proc):
        """Ask the window manager to make the website fullscreen, without waiting for it."""
        def fullscreen_finished(result):
            """Report a failure to put the launched website into fullscreen, if that app is still the active one."""
            if self.shell.active_app_process is not proc:
                return
            if isinstance(result, Exception):
                success, message = False, str(result)
            else:
                success, message = result
            if not success:
                log_error(f"Website fullscreen failed: {message}")
                self.failed.emit("Website Fullscreen Failed", message)

        self.shell.run_async(
            lambda: WindowActivationManager().fullscreen(proc.pid),
            fullscreen_finished,
        )

    def _hand_over_controller(self, controller_close_enabled):
        """Use the controller for the app cursor, or let go of it for apps that read it themselves."""
        if self.shell.browser_controller and hasattr(self.shell, "controller_thread"):
            self.shell.controller_thread.set_browser_pointer_enabled(True)
        elif hasattr(self.shell, "controller_thread") and not controller_close_enabled:
            # The app reads the controller itself (Moonlight, games): close the
            # shell's handle so inputs are not seen twice while it runs.
            self.shell.controller_thread.set_controllers_released(True)
            self.shell.controllers_released = True

    def _watch_process(self, proc, executable):
        """Wait on another thread until the application ends, then wake the shell."""
        def wait_and_restore():
            """Block on a worker thread until the application exits, then signal the shell to restore itself."""
            proc.wait()
            log_info(f"Application '{executable}' process exited with returncode {proc.returncode}")
            self.shell.app_finished_signal.emit()

        threading.Thread(target=wait_and_restore, daemon=True).start()

    def on_app_finished(self):
        """Reset the controller and browser input state after the running
        application exits, then let the shell come back.
        """
        log_info("Restoring shell interface after application exit.")
        if getattr(self.shell, "active_app_id", None) is not None:
            self.shell.app_manager.check_app_health(self.shell.active_app_id)
            self.ended.emit()
        self.shell.controller_router.cancel_controller_back_hold()
        self.keyboard_unneeded.emit()
        if hasattr(self.shell, "controller_thread"):
            self.shell.controller_thread.set_browser_pointer_enabled(False)
            self.shell.controller_thread.set_controllers_released(False)
            self.shell.controllers_released = False
        if self.shell.browser_controller:
            self.shell.browser_controller.close()
            self.shell.browser_controller = None
        self.stop_managed_antimicrox()
        self.control_centre_unneeded.emit()
        self.shell.active_app_process = None
        self.shell.active_app_id = None
        self.shell.active_app_controller_close_enabled = False
        self.shell.active_app_is_firefox = False
        if self.shell.overlay_button_listener is not None:
            self.shell.overlay_button_listener.configure(app_reason="")
        self.restored.emit()

    def terminate_active_app(self):
        """Ask the running application's whole process group to exit.

        Apps are started in their own session, so signalling the group also
        closes helper processes a launcher (for example Steam) spawned.
        """
        process = self.shell.active_app_process
        if process is None or process.poll() is not None:
            return
        try:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                return
            except PermissionError:
                process.terminate()
            if getattr(self.shell, "active_app_id", None) is not None:
                self.shell.app_manager.mark_app_stopping(self.shell.active_app_id)
        except OSError as error:
            log_error(f"Failed to close launched application: {error}", details=str(error))

    def close_active_app_on_back_hold(self):
        """Terminate the running application after controller Back has been held
        long enough, unless the shell state changed since the hold began.
        """
        held = self.shell.controller_router.controller_back_hold
        self.shell.controller_router.controller_back_hold = None
        process = self.shell.active_app_process
        if (
            held is None or not self.shell.shell_sleeping or self.shell.controller_capture_active
            or self.shell.shortcut_keyboard is not None or self.shell.shortcut_keyboard_error is not None
            or process is None or not self.shell.active_app_controller_close_enabled
        ):
            return
        log_info("Closing the launched application after holding controller Back.")
        self.terminate_active_app()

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

    def activate_managed_app(self, app_id):
        """Raise a managed app window through the available compositor."""
        app_info = self.shell.app_switcher_widget.app_manager.get_app_info(app_id)
        if app_info is None or app_info.pid is None:
            self.failed.emit("App Unavailable", "The selected application is not running.")
            return
        success, message = WindowActivationManager().activate(app_info.pid)
        if not success:
            log_error(f"Could not switch to managed app {app_id}: {message}")
            self.failed.emit("App Switch Failed", message)
