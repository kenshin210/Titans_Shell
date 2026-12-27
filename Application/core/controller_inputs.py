"""What the controller can do: actions, their buttons, names for people, and settings.

An input is written the way the controller profiles store it: ``button:0``,
``hat:up``, ``axis:1:negative``, or two buttons held together such as
``guide+b`` or ``button:6+button:3``. ``guide``, ``x`` and ``b`` are found
through SDL, so they are right on every controller SDL knows.
"""

from dataclasses import dataclass

from Application.core.config import DEFAULT_CONTROLLER_BINDINGS

# Profiles from before this number may still close apps with the Xbox button.
PROFILE_VERSION = 2

# action -> what Settings calls it
ACTIONS = {
    "up": "Move up",
    "down": "Move down",
    "left": "Move left",
    "right": "Move right",
    "select": "Select",
    "back": "Back",
    "previous_tab": "Previous tab (keyboard: delete)",
    "next_tab": "Next tab (keyboard: space)",
    "keyboard": "Open the on-screen keyboard",
    "keyboard_delete": "Delete on the on-screen keyboard",
    "control_centre": "Control Centre, extra button",
    "close_app": "Close the running app",
}
# Without these Titans could not be used with the controller any more.
ESSENTIAL = ("up", "down", "left", "right", "select", "back")
# Opened by two buttons held together.
CHORD_ACTIONS = ("keyboard",)
# View + Menu can open the Control Centre.
RESERVED_BUTTONS = {"button:6", "button:7"}

_NAMES = {
    "guide": "Xbox", "x": "X", "b": "B",
    "button:0": "A", "button:1": "B", "button:2": "X", "button:3": "Y", "button:4": "LB", "button:5": "RB",
    "button:6": "View", "button:7": "Menu", "button:8": "Xbox",
    "button:9": "Left stick press", "button:10": "Right stick press",
    "hat:up": "D-pad up", "hat:down": "D-pad down", "hat:left": "D-pad left", "hat:right": "D-pad right",
    "axis:0:negative": "Left stick left", "axis:0:positive": "Left stick right",
    "axis:1:negative": "Left stick up", "axis:1:positive": "Left stick down",
    "axis:2:positive": "Left trigger", "axis:5:positive": "Right trigger",
    "axis:3:negative": "Right stick left", "axis:3:positive": "Right stick right",
    "axis:4:negative": "Right stick up", "axis:4:positive": "Right stick down",
}


def describe_input(name):
    """Return the name of an input as printed on an Xbox controller."""
    if "+" in name:
        return " + ".join(describe_input(part) for part in name.split("+"))
    if name in _NAMES:
        return _NAMES[name]
    kind, _, rest = name.partition(":")
    return f"{kind.title()} {rest.replace(':', ' ')}".strip()


def describe_inputs(names):
    """Return the names of several inputs, or "Not assigned"."""
    return ", ".join(describe_input(name) for name in names) or "Not assigned"


# ------------------------------------------------------------------ profiles
def new_profile(name):
    """Return a controller profile with the default buttons."""
    return {
        "name": name,
        "version": PROFILE_VERSION,
        "bindings": {action: list(inputs) for action, inputs in DEFAULT_CONTROLLER_BINDINGS.items()},
    }


def profile_bindings(profile):
    """Return action -> inputs of a stored profile, with defaults for what it does not say."""
    stored = profile.get("bindings") if isinstance(profile, dict) else None
    stored = stored if isinstance(stored, dict) else {}
    bindings = {}
    for action, inputs in stored.items():
        default = DEFAULT_CONTROLLER_BINDINGS.get(action, [])
        if isinstance(inputs, str):
            # Old profiles had one input per action; the stick kept working next to it.
            inputs = [inputs, *(name for name in default if name.startswith("axis:"))]
        if not isinstance(inputs, list):
            inputs = default
        bindings[action] = list(dict.fromkeys(name for name in inputs if isinstance(name, str) and name))
    version = profile.get("version") if isinstance(profile, dict) else None
    if version != PROFILE_VERSION and bindings.get("close_app") == ["button:8"]:
        bindings["close_app"] = []  # The Xbox button used to close apps by default.
    used = {name for inputs in bindings.values() for name in inputs}
    for action, inputs in DEFAULT_CONTROLLER_BINDINGS.items():
        # A button the profile uses for something else keeps doing that.
        bindings.setdefault(action, [name for name in inputs if name not in used])
    return bindings


def assign(bindings, action, name, replace):
    """Give an input to an action; returns what else changed, or why it was refused.

    An input does one thing, so another action loses it. An essential action
    never ends up without an input: with ``replace`` the two actions swap,
    otherwise nothing changes. Returns ``(changed, message)``.
    """
    previous = bindings.get(action, [])
    owner = next((other for other, inputs in bindings.items() if other != action and name in inputs), None)
    message = ""
    if owner is not None:
        remaining = [item for item in bindings[owner] if item != name]
        title = ACTIONS.get(owner, owner)
        if not remaining and owner in ESSENTIAL:
            remaining = [item for item in previous if item != name] if replace else []
            if not remaining:
                return False, f"{describe_input(name)} is the only button for “{title}”. Give that another button first."
        bindings[owner] = remaining
        message = f"“{title}” is now: {describe_inputs(remaining)}."
    bindings[action] = [name] if replace else [*(item for item in previous if item != name), name]
    return True, message


def reset_action(bindings, action):
    """Give an action its default inputs back, taking them from whatever uses them now."""
    waiting, done = [action], set()
    while waiting:
        current = waiting.pop()
        done.add(current)
        default = list(DEFAULT_CONTROLLER_BINDINGS.get(current, []))
        bindings[current] = default
        for other, inputs in bindings.items():
            if other in done or not set(inputs) & set(default):
                continue
            bindings[other] = [name for name in inputs if name not in default]
            if not bindings[other] and other in ESSENTIAL:
                waiting.append(other)


# The buttons in use, for hints in dialogs that do not know the shell.
_active = {}


def set_active(controller_bindings):
    """Remember the input -> action mapping that is in use."""
    _active.clear()
    _active.update(controller_bindings)


def inputs_for(action):
    """Return the inputs that do an action right now."""
    bindings = _active or {name: key for key, names in DEFAULT_CONTROLLER_BINDINGS.items() for name in names}
    return [name for name, value in bindings.items() if value == action]


# ------------------------------------------------------------------ settings
@dataclass(frozen=True)
class NumberSetting:
    """A controller setting with a slider."""

    key: str
    label: str
    default: int
    limits: tuple
    step: int
    suffix: str = ""

    def read(self, config):
        """Return the chosen value, kept inside its limits."""
        value = config.get(self.key, self.default)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
            value = self.default
        return int(max(self.limits[0], min(self.limits[1], value)))


STICK_DISTANCE = NumberSetting("_controller_stick_distance", "How far to push the stick", 50, (20, 90), 5, "%")
REPEAT_DELAY = NumberSetting("_controller_repeat_delay", "Holding the stick: wait before moving on", 350, (150, 1000), 50, " ms")
REPEAT_INTERVAL = NumberSetting("_controller_repeat_interval", "Holding the stick: time between steps", 90, (30, 300), 10, " ms")
BACK_HOLD_TIME = NumberSetting("_controller_back_hold_ms", "Holding Back: time until the app closes", 1200, (500, 5000), 100, " ms")
CURSOR_SPEED = NumberSetting("_browser_cursor_sensitivity", "Cursor speed", 18, (1, 40), 1)
CURSOR_DEAD_ZONE = NumberSetting("_controller_cursor_dead_zone", "Cursor dead zone (raise it when the cursor drifts)", 18, (5, 50), 1, "%")

BACK_HOLD = "_controller_back_hold"          # hold Back to close an app that allows it; default on
SWAP_TRIGGERS = "_controller_swap_triggers"  # left trigger clicks instead of the right one; default off
