import json
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal

from .config import CONTROLLER_INPUTS_DIR, DEFAULT_CONTROLLER_BINDINGS

from Application.ui.Settings.DebugLogging import log_error, log_info, log_warning

# Keep pygame's import banner out of the log; it is not a sign that it started.
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
try:
    import pygame
    PYGAME_AVAILABLE = True
except Exception:  # missing or broken install: controller support is off
    pygame = None
    PYGAME_AVAILABLE = False


@contextmanager
def _background_joystick_events():
    """Temporarily allow SDL joystick events while the shell window is unfocused.

    Sets SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS for the duration of the context
    and restores the previous environment value afterwards.
    """
    name = "SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"
    previous = os.environ.get(name)
    os.environ[name] = "1"
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = previous


class AxisRepeater:
    def __init__(self):
        """Track held analogue axes so direction input can auto-repeat."""
        self.active_axes = {}

    def update(self, instance_id, axis, value, now):
        """Convert an axis motion into a direction input past the 0.5 deadzone.

        Returns the new axis input name when the direction changes, schedules
        the first repeat 0.35s later, and clears the axis when it recentres.
        """
        key = (instance_id, axis)
        if value <= -0.5:
            axis_input = f"axis:{axis}:negative"
        elif value >= 0.5:
            axis_input = f"axis:{axis}:positive"
        else:
            self.active_axes.pop(key, None)
            return None

        current = self.active_axes.get(key)
        if current is None or current[0] != axis_input:
            self.active_axes[key] = (axis_input, now + 0.35)
            return axis_input
        return None

    def due(self, now):
        """Return held-axis inputs whose repeat time has arrived and reschedule them."""
        inputs = []
        for key, (axis_input, next_repeat) in self.active_axes.items():
            if now >= next_repeat:
                inputs.append(axis_input)
                self.active_axes[key] = (axis_input, now + 0.09)
        return inputs

    def remove(self, instance_id):
        """Forget held axes belonging to a disconnected controller."""
        for key in list(self.active_axes):
            if key[0] == instance_id:
                del self.active_axes[key]

    def clear(self):
        """Forget all held axes, for example after a joystick subsystem reset."""
        self.active_axes.clear()


class PygameControllerThread(QThread):
    raw_input = pyqtSignal(str)
    controller_input = pyqtSignal(str, bool)
    initialized = pyqtSignal()
    button_pressed = pyqtSignal(int, int)
    button_released = pyqtSignal(int, int)
    controller_removed = pyqtSignal(int)
    controllers_reset = pyqtSignal()
    axis_repeat = pyqtSignal(str)
    keyboard_shortcut = pyqtSignal()
    browser_pointer = pyqtSignal(float, float, float, float)
    browser_pointer_error = pyqtSignal(str)

    def __init__(self, parent=None):
        """Prepare the polling thread's stop flag and browser pointer toggle."""
        super().__init__(parent)
        self._stop_event = threading.Event()
        self._browser_pointer_enabled = threading.Event()
        self._released = threading.Event()

    def set_controllers_released(self, released):
        """Close (True) or reopen (False) every controller device.

        While an app that reads the controller itself runs (for example
        Moonlight), the shell lets go of the devices so the app is the only
        program using them and inputs are not handled twice.
        """
        if released:
            self._released.set()
        else:
            self._released.clear()

    def set_browser_pointer_enabled(self, enabled):
        """Toggle emission of browser_pointer samples for mouse control."""
        if enabled:
            self._browser_pointer_enabled.set()
        else:
            self._browser_pointer_enabled.clear()

    def stop(self):
        """Ask the polling loop to exit so the thread can finish."""
        self._stop_event.set()
        self.requestInterruption()

    def run(self):
        """Poll pygame for controller events and emit them as Qt signals.

        Detects hot-plugged controllers, maps buttons/hats/axes to shell
        inputs, drives axis auto-repeat and the browser mouse pointer, and
        recovers the joystick subsystem after polling errors.
        """
        if not PYGAME_AVAILABLE or pygame is None:
            log_warning("pygame-ce module not available. Gamepad input disabled.")
            self.initialized.emit()
            return

        try:
            with _background_joystick_events():
                pygame.init()
                pygame.joystick.init()
        except Exception as error:
            log_error(f"Failed to initialize pygame joystick subsystem: {error}")
            self.initialized.emit()
            return

        joysticks = {}
        axis_repeater = AxisRepeater()
        pointer_poller = None
        pointer_error_reported = False
        shortcuts = ControllerShortcut()
        initialized = False

        def emit_input(input_name, is_x=False):
            """Emit a controller input on both the mapped and raw signals."""
            self.controller_input.emit(input_name, is_x)
            self.raw_input.emit(input_name)

        released = False
        while not self._stop_event.is_set() and not self.isInterruptionRequested():
            try:
                if self._released.is_set():
                    if not released:
                        released = True
                        if pointer_poller is not None:
                            pointer_poller.close()
                            pointer_poller = None
                        try:
                            from pygame._sdl2 import controller as sdl_controller
                            sdl_controller.quit()
                        except Exception:
                            pass
                        joysticks.clear()
                        axis_repeater.clear()
                        shortcuts = ControllerShortcut()
                        pygame.joystick.quit()
                        self.controllers_reset.emit()
                        log_info("Released controllers while an app uses them.")
                    self._stop_event.wait(0.1)
                    continue
                if released:
                    released = False
                    pointer_error_reported = False
                    log_info("Reopening controllers for the shell.")
                if not pygame.joystick.get_init():
                    with _background_joystick_events():
                        pygame.joystick.init()
                    joysticks.clear()
                    axis_repeater.clear()
                    # Drop presses made while the devices were closed.
                    pygame.event.clear()
                    self.controllers_reset.emit()
                    log_info("Reinitialized pygame joystick subsystem.")

                pygame.event.pump()

                if pointer_poller is None and not pointer_error_reported:
                    try:
                        from pygame._sdl2 import controller as sdl_controller
                        sdl_controller.init()
                        pointer_poller = BrowserPointerPoller(pygame, sdl_controller)
                    except (ImportError, pygame.error) as error:
                        log_error(f"Controller shortcut and browser mouse unavailable: {error}")
                        self.browser_pointer_error.emit(str(error))
                        pointer_error_reported = True
                if pointer_poller is not None:
                    pointer_poller.sync()

                for joystick_index in range(pygame.joystick.get_count()):
                    if joystick_index not in joysticks:
                        joystick = pygame.joystick.Joystick(joystick_index)
                        joystick.init()
                        joysticks[joystick_index] = joystick
                        log_info(
                            f"Pygame-ce detected controller: {joystick.get_name()} "
                            f"(ID: {joystick_index})"
                        )

                if not initialized:
                    initialized = True
                    self.initialized.emit()

                for event in pygame.event.get():
                    if event.type == pygame.JOYBUTTONDOWN:
                        mapping = pointer_poller.button_mapping(event.instance_id) if pointer_poller else None
                        inputs, activate = shortcuts.button(event.instance_id, event.button, True, mapping)
                        for input_name in inputs:
                            self.button_pressed.emit(event.instance_id, event.button)
                            x_button = mapping[1] if mapping else 2
                            emit_input(input_name, event.button == x_button)
                        if activate:
                            self.keyboard_shortcut.emit()
                    elif event.type == pygame.JOYBUTTONUP:
                        self.button_released.emit(event.instance_id, event.button)
                        mapping = pointer_poller.button_mapping(event.instance_id) if pointer_poller else None
                        inputs, activate = shortcuts.button(event.instance_id, event.button, False, mapping)
                        for input_name in inputs:
                            emit_input(input_name)
                        if activate:
                            self.keyboard_shortcut.emit()
                    elif event.type == pygame.JOYDEVICEREMOVED:
                        self.controller_removed.emit(event.instance_id)
                        shortcuts.remove(event.instance_id)
                        axis_repeater.remove(event.instance_id)
                        joysticks.clear()
                    elif event.type == pygame.JOYHATMOTION:
                        hat_x, hat_y = event.value
                        if hat_x == 1:
                            emit_input("hat:right")
                        elif hat_x == -1:
                            emit_input("hat:left")
                        if hat_y == 1:
                            emit_input("hat:up")
                        elif hat_y == -1:
                            emit_input("hat:down")
                    elif event.type == pygame.JOYAXISMOTION:
                        axis_input = axis_repeater.update(
                            event.instance_id, event.axis, event.value, time.monotonic()
                        )
                        if axis_input:
                            emit_input(axis_input)

                for axis_input in axis_repeater.due(time.monotonic()):
                    self.axis_repeat.emit(axis_input)

                if self._browser_pointer_enabled.is_set():
                    if pointer_poller is not None:
                        self.browser_pointer.emit(*pointer_poller.sample())

                self._stop_event.wait(0.03)
            except Exception as error:
                if self._stop_event.is_set() or self.isInterruptionRequested():
                    break
                axis_repeater.clear()
                self.controllers_reset.emit()
                if self._browser_pointer_enabled.is_set():
                    self.browser_pointer.emit(0.0, 0.0, 0.0, 0.0)
                log_warning(f"Pygame controller polling error: {error}")
                if not initialized:
                    initialized = True
                    self.initialized.emit()
                if not pygame.joystick.get_init():
                    try:
                        with _background_joystick_events():
                            pygame.joystick.init()
                        joysticks.clear()
                        log_info("Recovered pygame joystick subsystem after polling error.")
                    except Exception as init_error:
                        log_error(f"Failed to recover pygame joystick subsystem: {init_error}")
                self._stop_event.wait(2)

        if pointer_poller is not None:
            pointer_poller.close()
        pygame.quit()


class ControllerShortcut:
    """Reserve guide while held; replay it unless a keyboard shortcut was used."""

    def __init__(self):
        """Track which controllers currently hold the guide button."""
        self.held_guide = {}

    def button(self, instance_id, button, pressed, mapping):
        """Filter a button event through the guide-button shortcut logic.

        Returns (inputs_to_emit, activate_shortcut): holding guide and
        pressing X/B triggers the keyboard shortcut once; releasing an unused
        guide replays it as a normal button input.
        """
        guide, x, b = mapping if mapping else (None, None, None)
        if button == guide:
            if pressed:
                self.held_guide[instance_id] = False
                return [], False
            used = self.held_guide.pop(instance_id, None)
            return ([f"button:{button}"] if used is False else []), False
        if pressed and button in (x, b) and instance_id in self.held_guide:
            if not self.held_guide[instance_id]:
                self.held_guide[instance_id] = True
                return [], True
            return [], False
        return ([f"button:{button}"] if pressed else []), False

    def remove(self, instance_id):
        """Forget the guide state of a disconnected controller."""
        self.held_guide.pop(instance_id, None)


class BrowserPointerPoller:
    """Read SDL-mapped axes, which are independent of raw joystick axis numbers."""

    def __init__(self, pygame_module, controller_module):
        """Store the pygame modules and start with no opened SDL controllers."""
        self.pygame = pygame_module
        self.controller_module = controller_module
        self.controllers = {}
        self.unsupported = set()

    def sync(self):
        """Open SDL controllers for new joysticks and drop disconnected ones.

        Joysticks without an SDL gamepad mapping are remembered as
        unsupported so the warning is only logged once.
        """
        connected = set()
        for index in range(self.pygame.joystick.get_count()):
            joystick = self.pygame.joystick.Joystick(index)
            if not joystick.get_init():
                joystick.init()
            instance_id = joystick.get_instance_id()
            connected.add(instance_id)
            if instance_id not in self.controllers and instance_id not in self.unsupported:
                if self.controller_module.is_controller(index):
                    self.controllers[instance_id] = self.controller_module.Controller(index)
                else:
                    self.unsupported.add(instance_id)
                    log_warning(f"Controller '{joystick.get_name()}' has no SDL gamepad mapping; browser mouse unavailable.")

        for instance_id in set(self.controllers) - connected:
            self.controllers.pop(instance_id).quit()
        self.unsupported.intersection_update(connected)

    def button_mapping(self, instance_id):
        """Return the raw button numbers for (guide, x, b) from the SDL mapping.

        Entries that are not plain button bindings become None; returns None
        entirely when neither X nor B maps to a usable button.
        """
        controller = self.controllers.get(instance_id)
        if controller is None or not controller.attached():
            return None
        mapping = controller.get_mapping()
        names = (mapping.get("guide", ""), mapping.get("x", ""), mapping.get("b", ""))
        buttons = tuple(int(name[1:]) if name.startswith("b") and name[1:].isdigit() else None
                        for name in names)
        return buttons if any(button is not None for button in buttons[1:]) else None

    def sample(self):
        """Combine every controller's right stick and triggers into one clamped
        (x, y, left, right) tuple for the browser mouse pointer."""
        self.sync()
        x = y = left = right = 0.0
        for controller in self.controllers.values():
            if not controller.attached():
                continue
            x += controller.get_axis(self.pygame.CONTROLLER_AXIS_RIGHTX) / 32767.0
            y += controller.get_axis(self.pygame.CONTROLLER_AXIS_RIGHTY) / 32767.0
            left = max(left, controller.get_axis(self.pygame.CONTROLLER_AXIS_TRIGGERLEFT) / 32767.0)
            right = max(right, controller.get_axis(self.pygame.CONTROLLER_AXIS_TRIGGERRIGHT) / 32767.0)
        return tuple(max(-1.0, min(1.0, value)) for value in (x, y, left, right))

    def close(self):
        """Release every opened SDL controller."""
        for controller in self.controllers.values():
            controller.quit()
        self.controllers.clear()


def load_controller_bindings(profile_name):
    """Load a controller profile and return an input-name -> action mapping.

    Creates the profile with default bindings when missing, repairs invalid
    JSON by backing it up and resetting to defaults, and keeps the default
    axis inputs for directions when a profile only lists a single input.
    """
    profile_path = CONTROLLER_INPUTS_DIR / Path(profile_name).name
    bindings = DEFAULT_CONTROLLER_BINDINGS
    try:
        if not profile_path.exists():
            CONTROLLER_INPUTS_DIR.mkdir(parents=True, exist_ok=True)
            with profile_path.open("w", encoding="utf-8") as profile_file:
                json.dump(
                    {"name": profile_path.stem, "bindings": DEFAULT_CONTROLLER_BINDINGS},
                    profile_file,
                    indent=4,
                )
                profile_file.write("\n")
            log_info(f"Created default controller profile at {profile_path}")

        with profile_path.open("r", encoding="utf-8") as profile_file:
            profile_data = json.load(profile_file)
        if isinstance(profile_data, dict) and isinstance(profile_data.get("bindings"), dict):
            bindings = {**DEFAULT_CONTROLLER_BINDINGS, **profile_data["bindings"]}
    except json.JSONDecodeError as error:
        backup_path = profile_path.with_name(
            f"{profile_path.stem}.invalid-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}{profile_path.suffix}"
        )
        try:
            profile_path.replace(backup_path)
            with profile_path.open("w", encoding="utf-8") as profile_file:
                json.dump(
                    {"name": profile_path.stem, "bindings": DEFAULT_CONTROLLER_BINDINGS},
                    profile_file,
                    indent=4,
                )
                profile_file.write("\n")
            log_warning(
                f"Invalid controller profile {profile_path} was reset to defaults.",
                details=f"{error}; original backed up to {backup_path}",
            )
        except OSError as repair_error:
            log_warning(
                f"Could not repair controller profile {profile_path}; using default bindings.",
                details=f"{error}; {repair_error}",
            )
    except OSError as error:
        log_warning(
            f"Could not load controller profile {profile_path}; using default bindings.",
            details=str(error),
        )

    controller_bindings = {}
    for action, input_names in bindings.items():
        if not isinstance(action, str):
            continue
        if isinstance(input_names, str):
            input_names = [input_names]
            if action in ("up", "down", "left", "right"):
                default_axis_input = DEFAULT_CONTROLLER_BINDINGS[action][1]
                if default_axis_input not in input_names:
                    input_names.append(default_axis_input)
        if not isinstance(input_names, list):
            continue
        for input_name in input_names:
            if isinstance(input_name, str) and input_name:
                controller_bindings[input_name] = action
    return controller_bindings


def map_raw_input(input_name, controller_bindings):
    """Translate a raw controller input name into its bound shell action."""
    return controller_bindings.get(input_name)
