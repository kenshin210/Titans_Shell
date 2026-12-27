import json
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal

from .config import CONTROLLER_INPUTS_DIR, DEFAULT_CONTROLLER_BINDINGS
from .controller_inputs import new_profile, profile_bindings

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
        self.configure()

    def configure(self, distance=0.5, delay=0.35, interval=0.09):
        """Set how far a stick must be pushed, and the times before and between repeats."""
        self.distance, self.delay, self.interval = distance, delay, interval

    def update(self, instance_id, axis, value, now, trigger=False):
        """Convert an axis motion into a direction input once it is pushed far enough.

        Returns the new axis input name when the direction changes, schedules
        the first repeat, and clears the axis when it recentres. A trigger
        rests at the negative end, so it only has a positive direction.
        """
        key = (instance_id, axis)
        if value <= -self.distance and not trigger:
            axis_input = f"axis:{axis}:negative"
        elif value >= self.distance:
            axis_input = f"axis:{axis}:positive"
        else:
            self.active_axes.pop(key, None)
            return None

        current = self.active_axes.get(key)
        if current is None or current[0] != axis_input:
            self.active_axes[key] = (axis_input, now + self.delay)
            return axis_input
        return None

    def due(self, now):
        """Return held-axis inputs whose repeat time has arrived and reschedule them."""
        inputs = []
        for key, (axis_input, next_repeat) in self.active_axes.items():
            if now >= next_repeat:
                inputs.append(axis_input)
                self.active_axes[key] = (axis_input, now + self.interval)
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
    raw_button = pyqtSignal(int, bool)  # every press and release, before shortcuts are taken out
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
        self._chords = tuple(DEFAULT_CONTROLLER_BINDINGS["keyboard"])
        self._stick = (0.5, 0.35, 0.09)

    def configure(self, chords=None, stick=None):
        """Change the button pairs that open the keyboard, or the stick (distance, delay, interval)."""
        if chords is not None:
            self._chords = tuple(chords)
        if stick is not None:
            self._stick = tuple(stick)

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
            """Emit a controller input on both the raw and mapped signals.

            Raw first: the press that starts assigning a button must not be the one it gets.
            """
            self.raw_input.emit(input_name)
            self.controller_input.emit(input_name, is_x)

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

                shortcuts.chords = self._chords
                axis_repeater.configure(*self._stick)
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
                        self.raw_button.emit(event.button, True)
                        mapping = pointer_poller.button_mapping(event.instance_id) if pointer_poller else None
                        inputs, activate = shortcuts.button(event.instance_id, event.button, True, mapping)
                        for input_name in inputs:
                            self.button_pressed.emit(event.instance_id, event.button)
                            x_button = mapping[1] if mapping else 2
                            emit_input(input_name, event.button == x_button)
                        if activate:
                            self.keyboard_shortcut.emit()
                    elif event.type == pygame.JOYBUTTONUP:
                        self.raw_button.emit(event.button, False)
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
                            event.instance_id, event.axis, event.value, time.monotonic(),
                            trigger=bool(pointer_poller)
                            and event.axis in pointer_poller.triggers.get(event.instance_id, ()),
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


def chord_buttons(chord, mapping):
    """Return the raw numbers of a chord's two buttons, or None when the controller lacks one.

    The mapping is (guide, x, b) from SDL; without one, an Xbox controller is assumed.
    """
    names = dict(zip(("guide", "x", "b"), mapping or (8, 2, 1)))
    buttons = tuple(
        int(part[7:]) if part.startswith("button:") and part[7:].isdigit() else names.get(part)
        for part in chord.split("+")
    )
    return buttons if len(buttons) == 2 and None not in buttons else None


class ControllerShortcut:
    """Find the button pairs that open the on-screen keyboard.

    The first button of a pair is kept back while it is held and passed on when
    it is let go, unless the second one was pressed with it.
    """

    def __init__(self, chords=tuple(DEFAULT_CONTROLLER_BINDINGS["keyboard"])):
        """Watch for these pairs, for example ``guide+b``."""
        self.chords = tuple(chords)
        self.held = {}  # controller -> {first button that is held: whether it was used}

    def button(self, instance_id, button, pressed, mapping):
        """Filter a button event; returns (inputs_to_emit, activate_shortcut).

        Every press of the second button activates the shortcut again while the
        first one stays held.
        """
        held = self.held.setdefault(instance_id, {})
        if not pressed:
            return ([f"button:{button}"] if held.pop(button, None) is False else []), False
        pairs = [pair for pair in (chord_buttons(chord, mapping) for chord in self.chords) if pair]
        for first in held:
            if (first, button) in pairs:
                held[first] = True
                return [], True
        if any(button == first for first, _second in pairs):
            held[button] = False
            return [], False
        return [f"button:{button}"], False

    def remove(self, instance_id):
        """Forget what is held on a disconnected controller."""
        self.held.pop(instance_id, None)


class BrowserPointerPoller:
    """Read SDL-mapped axes, which are independent of raw joystick axis numbers."""

    def __init__(self, pygame_module, controller_module):
        """Store the pygame modules and start with no opened SDL controllers."""
        self.pygame = pygame_module
        self.controller_module = controller_module
        self.controllers = {}
        self.triggers = {}  # instance id -> axis numbers of its triggers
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
                    controller = self.controllers[instance_id] = self.controller_module.Controller(index)
                    mapping = controller.get_mapping()
                    names = (mapping.get("lefttrigger", ""), mapping.get("righttrigger", ""))
                    self.triggers[instance_id] = {
                        int(name[1:]) for name in names if name.startswith("a") and name[1:].isdigit()
                    }
                else:
                    self.unsupported.add(instance_id)
                    log_warning(f"Controller '{joystick.get_name()}' has no SDL gamepad mapping; browser mouse unavailable.")

        for instance_id in set(self.controllers) - connected:
            self.triggers.pop(instance_id, None)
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

    Creates the profile with default bindings when missing and repairs invalid
    JSON by backing it up and resetting to defaults.
    """
    profile_path = CONTROLLER_INPUTS_DIR / Path(profile_name).name
    profile_data = {}
    try:
        if not profile_path.exists():
            CONTROLLER_INPUTS_DIR.mkdir(parents=True, exist_ok=True)
            save_controller_profile(profile_path, new_profile(profile_path.stem))
            log_info(f"Created default controller profile at {profile_path}")
        with profile_path.open("r", encoding="utf-8") as profile_file:
            profile_data = json.load(profile_file)
    except json.JSONDecodeError as error:
        backup_path = profile_path.with_name(
            f"{profile_path.stem}.invalid-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}{profile_path.suffix}"
        )
        try:
            profile_path.replace(backup_path)
            save_controller_profile(profile_path, new_profile(profile_path.stem))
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
    return {
        name: action for action, inputs in profile_bindings(profile_data).items() for name in inputs
    }


def save_controller_profile(path, profile):
    """Write a controller profile."""
    with path.open("w", encoding="utf-8") as profile_file:
        json.dump(profile, profile_file, indent=4)
        profile_file.write("\n")


def map_raw_input(input_name, controller_bindings):
    """Translate a raw controller input name into its bound shell action."""
    return controller_bindings.get(input_name)
