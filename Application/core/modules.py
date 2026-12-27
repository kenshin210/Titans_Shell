"""Optional Titans Shell modules: each can be turned off, and a missing
dependency turns it off automatically instead of stopping the shell.

A module is active only when it is enabled in the configuration
(``_module_<key>``) and everything it needs (Python packages, programs) is
installed. Call ``is_active(config, key)`` before starting a feature.
"""

import importlib
import shutil
from dataclasses import dataclass, field

from Application.core import hardware


@dataclass(frozen=True)
class Module:
    key: str
    label: str
    description: str
    default: bool = True
    packages: tuple = ()
    commands: tuple = ()
    # How the change takes effect: "live" (immediately) or "restart".
    applies: str = "live"
    install_hint: str = ""
    # pacman package that provides the missing commands; its settings page can install it.
    system_package: str = ""
    # Optional (check, message): check() returns False when required hardware is absent.
    hardware: tuple = ()
    extra: dict = field(default_factory=dict, compare=False)

    @property
    def config_key(self):
        return f"_module_{self.key}"


MODULES = (
    Module(
        "control_centre", "Control Centre",
        "Menu over the Home screen or a running app: Wi-Fi, Bluetooth, volume, brightness, "
        "screen recording and performance.",
    ),
    Module(
        "control_centre_button", "Control Centre Controller Button",
        "Opens the Control Centre with the Xbox button, or with View + Menu while another "
        "application uses that button.",
        packages=("evdev",), install_hint="Install python-evdev in the Titans venv.",
    ),
    Module(
        "quick_settings", "Quick Settings",
        "Cards behind the Home gear button. When off, the button opens the full settings.",
    ),
    Module(
        "performance", "Performance Display",
        "Shows FPS, processor, graphics card, memory and temperatures on screen, also over "
        "fullscreen apps. Turn it on and off in the Control Centre.",
    ),
    Module(
        "fps_counter", "FPS Counter",
        "Starts apps with MangoHud so the Performance Display can show their FPS. Turn it off "
        "if an app does not start.",
        commands=("mangohud",), install_hint="Install the mangohud package.",
        system_package="mangohud",
    ),
    Module(
        "notifications", "Notification Inbox",
        "Keeps the notifications KDE shows while Titans runs, so they can be read later.",
        commands=("busctl",), install_hint="Install the systemd package.",
    ),
    Module(
        "background_video", "Video Background",
        "Plays the background video behind the Home screen. When off, a plain background is used.",
        packages=("cv2",), install_hint="Install python-opencv (opencv-python in the Titans venv).",
    ),
    Module(
        "weather", "Weather",
        "Shows the current weather on the Home screen and refreshes it every 30 minutes.",
    ),
    Module(
        "titans_cast", "Titans Cast",
        "Makes this PC a Cast receiver. When none is installed, Titans downloads and builds it in "
        "the background (about 7.5 GB); this can be turned off on its page.",
    ),
    Module(
        "screensaver", "Screensaver",
        "Idle screensaver with images, GIFs and videos (videos need OpenCV).",
    ),
    Module(
        "navigation_sounds", "Navigation Sounds",
        "Plays a sound when focus moves between buttons.",
        packages=("pygame",), install_hint="Install pygame-ce in the Titans venv.",
    ),
    Module(
        "controller", "Controller Support",
        "Game controller navigation and controller shortcuts.",
        packages=("pygame",), applies="restart", install_hint="Install pygame-ce in the Titans venv.",
    ),
    Module(
        "app_cursor", "In-App Controller Cursor",
        "Moves the mouse pointer with the controller in websites and apps that need one.",
        packages=("pygame", "evdev"), install_hint="Install pygame-ce and python-evdev in the Titans venv.",
    ),
    Module(
        "on_screen_keyboard", "On-Screen Keyboard",
        "Keyboard shortcut (Ctrl+Alt+K, or Xbox + B) that types into Titans or the running app. "
        "Also opens when a program asks for a password.",
    ),
    Module(
        "battery", "Controller Battery",
        "Shows the controller battery on the Home screen.",
    ),
    Module(
        "clock", "Home Clock",
        "Shows the time and date on the Home screen.",
    ),
    Module(
        "update_checks", "Automatic Update Checks",
        "Looks on GitHub for a new Titans version, and for missing packages, by itself. "
        "Check GitHub on the System Update page always works.",
    ),
    Module(
        "jellyfin_audio", "Jellyfin Audio",
        "Settings tab that sets up Dolby and DTS passthrough for Jellyfin. Turning it off "
        "leaves an applied fix in place.",
    ),
    Module(
        "global_shortcuts", "Global Keyboard Shortcuts",
        "Control Centre and on-screen keyboard shortcuts that also work while an app is open.",
        packages=("evdev",), applies="restart", install_hint="Install python-evdev in the Titans venv.",
    ),
    Module(
        "time_sync", "Internet Time Sync",
        "Sets the Home clock from an NTP server every 30 minutes. When off, the system clock is used.",
    ),
    Module(
        "bluetooth", "Bluetooth",
        "Bluetooth device settings.",
        commands=("bluetoothctl",), install_hint="Install bluez and bluez-utils.",
        hardware=(hardware.bluetooth_adapter_present, "no Bluetooth adapter was found"),
    ),
    Module(
        "kde_connect", "KDE Connect",
        "Pairs phones and other PCs: use a phone as touchpad, keyboard and media remote, and "
        "exchange files. Turning it off here leaves the KDE Connect service itself running.",
        commands=("kdeconnect-cli", "busctl"), install_hint="Install the kdeconnect package.",
        system_package="kdeconnect",
    ),
    Module(
        "screen_recorder", "Screen Recording",
        "Adds Screen Record to Quick Settings and the Control Centre. Recordings with sound are saved in "
        "Videos > Titans Recordings.",
        commands=("gpu-screen-recorder",),
        install_hint="Install it with Install Missing Packages under About Device > System Update.",
        system_package="gpu-screen-recorder",
    ),
    Module(
        "task_manager", "Task Manager",
        "Running apps, processes and network usage in Settings.",
    ),
    Module(
        "applications", "Applications",
        "Adds the Applications and Running Apps tabs to the Home screen for browsing and "
        "installing packages.",
        default=False,
    ),
)

_BY_KEY = {module.key: module for module in MODULES}


def get(key):
    """Return the module definition for ``key``."""
    return _BY_KEY[key]


_PACKAGE_WORKS = {}


def package_works(package):
    """True when the package imports cleanly (cached; a broken install counts as missing)."""
    if package not in _PACKAGE_WORKS:
        try:
            importlib.import_module(package)
            _PACKAGE_WORKS[package] = True
        except Exception:
            _PACKAGE_WORKS[package] = False
    return _PACKAGE_WORKS[package]


def missing_requirements(key):
    """List what the module needs but is not installed (empty when available)."""
    module = _BY_KEY[key]
    missing = []
    for package in module.packages:
        if not package_works(package):
            missing.append(f"Python package '{package}'")
    for command in module.commands:
        if shutil.which(command) is None:
            missing.append(f"program '{command}'")
    if module.hardware and not module.hardware[0]():
        missing.append(module.hardware[1])
    return missing


def is_enabled(config, key):
    """True when the user has the module turned on (regardless of availability)."""
    module = _BY_KEY[key]
    return bool(config.get(module.config_key, module.default))


def is_active(config, key):
    """True when the module is turned on and everything it needs is installed."""
    return is_enabled(config, key) and not missing_requirements(key)


def set_enabled(config, key, enabled):
    """Turn a module on or off in the configuration (caller saves it)."""
    config[_BY_KEY[key].config_key] = bool(enabled)


def status_text(config, key):
    """One-line description of why a module is or is not running."""
    module = _BY_KEY[key]
    missing = missing_requirements(key)
    if missing:
        text = "Unavailable: " + ", ".join(missing) + "."
        return f"{text} {module.install_hint}".strip()
    if not is_enabled(config, key):
        return "Turned off."
    return "On."
