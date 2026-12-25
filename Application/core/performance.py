"""On-screen performance display: settings, start-up and the FPS source.

The display is a small program of its own (``Application/osd.py``) that draws
above everything, fullscreen apps included. FPS can only be counted inside the
app that draws them, so apps are started with MangoHud when it is installed:
invisible, and only writing its measurements to a file the display reads.
"""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from PyQt6.QtCore import QObject, QProcess, QProcessEnvironment, pyqtSignal

from Application.core import modules
from Application.core.config import PROJECT_ROOT
from Application.ui.Settings.DebugLogging import log_info, log_warning

# key -> label, in display order
METRICS = {
    "fps": "FPS and frame time",
    "gpu": "Graphics card usage",
    "gpu_temp": "Graphics card temperature",
    "vram": "Graphics memory",
    "cpu": "Processor usage",
    "cpu_temp": "Processor temperature",
    "ram": "Memory",
    "network": "Network speed",
    "time": "Clock",
}
DEFAULT_METRICS = ["fps", "gpu", "gpu_temp", "vram", "cpu", "cpu_temp", "ram"]
POSITIONS = ("Top left", "Top right", "Bottom left", "Bottom right")
LAYOUTS = ("List", "One line")
INTERVALS = (500, 1000, 2000)
SIZE_RANGE = (60, 250)
OPACITY_RANGE = (0, 100)

MANGOHUD = "mangohud"
# Browsers get nothing from it, and Firefox refuses it.
_NO_FPS_PROGRAMS = {"firefox", "firefox-esr", "chromium", "google-chrome", "google-chrome-stable", "brave"}


def clean_options(config, accent="#DC143C"):
    """Read the display settings, replacing anything invalid by its default."""
    def number(key, default, limits):
        """Return a whole number within its limits."""
        value = config.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int):
            value = default
        return max(limits[0], min(limits[1], value))

    def choice(key, options, default):
        """Return a setting that is one of the options."""
        value = config.get(key, default)
        return value if value in options else default

    metrics = config.get("_performance_metrics", DEFAULT_METRICS)
    if not isinstance(metrics, list):
        metrics = DEFAULT_METRICS
    return {
        "metrics": [key for key in METRICS if key in metrics],
        "position": choice("_performance_position", POSITIONS, POSITIONS[0]),
        "layout": choice("_performance_layout", LAYOUTS, LAYOUTS[0]),
        "size": number("_performance_size", 100, SIZE_RANGE),
        "opacity": number("_performance_opacity", 60, OPACITY_RANGE),
        "interval": choice("_performance_interval", INTERVALS, 1000),
        "accent": accent,
    }


def fps_folder():
    """Return the folder in memory where MangoHud writes, for this user only."""
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    return Path(base) / f"titans-fps-{os.getuid()}"


def fps_launch(config, command):
    """Return (command, extra environment) that lets the FPS of an app be counted."""
    if (
        not modules.is_active(config, "performance")
        or not modules.is_active(config, "fps_counter")
        or Path(command[0]).name in _NO_FPS_PROGRAMS
    ):
        return command, {}
    folder = fps_folder()
    try:
        folder.mkdir(mode=0o700, exist_ok=True)
        for old in folder.glob("*.csv"):
            old.unlink(missing_ok=True)
        settings = folder / "MangoHud.conf"
        # Hiding it with no_display would also stop the measurements.
        settings.write_text(
            "fps_only\nalpha=0\nbackground_alpha=0\nfont_size=4\nhud_no_margin\n"
            f"autostart_log=1\nlog_interval=500\noutput_folder={folder}\n"
            "toggle_hud=\ntoggle_logging=\n",
            encoding="utf-8",
        )
    except OSError as error:
        log_warning(f"FPS will not be counted: {error}")
        return command, {}
    return [shutil.which(MANGOHUD), *command], {"MANGOHUD_CONFIGFILE": str(settings)}


class PerformanceDisplay(QObject):
    """Runs the display program for the shell."""

    changed = pyqtSignal()

    def __init__(self, shell):
        """Nothing runs until something has to be shown."""
        super().__init__(shell)
        self.shell = shell
        self.process = None
        self._failed = ""

    @property
    def visible(self):
        """True when the user has the performance display on."""
        return bool(self.shell.config.get("_performance_visible", False)) and modules.is_enabled(
            self.shell.config, "performance"
        )

    def set_visible(self, visible):
        """Turn the display on or off and remember it."""
        self.shell.config["_performance_visible"] = bool(visible)
        self.shell.save_config_file()
        self.apply()

    def fps_hint(self):
        """Explain why no FPS can be shown, or return ''."""
        if "fps" not in clean_options(self.shell.config)["metrics"]:
            return ""
        if not modules.is_enabled(self.shell.config, "fps_counter"):
            return "FPS is off: turn on the FPS Counter module."
        if modules.missing_requirements("fps_counter"):
            return "FPS needs the mangohud package. Install it in Settings > Applications > Performance."
        return "FPS appears for apps started from Titans after this."

    def apply(self):
        """Bring the display in line with the settings."""
        if self.visible:
            self._send({
                "show": clean_options(self.shell.config, self.shell.get_theme_color()),
                "fps_folder": str(fps_folder()) if modules.is_active(self.shell.config, "fps_counter") else "",
            })
        elif self.process is not None:
            self._send({"show": None})
        self.changed.emit()

    def show_message(self, text, seconds=7):
        """Show a pop-up above everything, also above a fullscreen app."""
        self._send({"message": text, "seconds": seconds, "accent": self.shell.get_theme_color()})

    def shutdown(self):
        """End the display program."""
        process, self.process = self.process, None
        if process is not None:
            process.blockSignals(True)
            process.closeWriteChannel()
            if not process.waitForFinished(1500):
                process.kill()
                process.waitForFinished(1000)

    def _send(self, message):
        """Pass a message to the display program, starting it when needed."""
        if self.process is None:
            self._start()
        self.process.write(json.dumps(message).encode() + b"\n")

    def _start(self):
        """Start the display program."""
        process = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        if environment.contains("DISPLAY") and environment.value("QT_QPA_PLATFORM") != "offscreen":
            # Only an X11 (XWayland) window may lie above a fullscreen app.
            environment.insert("QT_QPA_PLATFORM", "xcb")
        process.setProcessEnvironment(environment)
        process.setWorkingDirectory(str(PROJECT_ROOT))
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.finished.connect(lambda *_args: self._ended(process))
        process.errorOccurred.connect(
            lambda error: self._ended(process) if error == QProcess.ProcessError.FailedToStart else None
        )
        self.process = process
        process.start(sys.executable, ["-m", "Application.osd"])
        log_info("Started the on-screen display.")

    def _ended(self, process):
        """Forget a display program that ended by itself; the next message starts a new one."""
        if process is not self.process:
            return
        self.process = None
        output = bytes(process.readAllStandardOutput()).decode(errors="replace").strip()
        if process.exitCode():
            log_warning("The on-screen display stopped.", details=output[-1000:])
        process.deleteLater()


def display_for(shell):
    """Return the shell-wide performance display, creating it on first use."""
    if getattr(shell, "_performance_display", None) is None:
        shell._performance_display = PerformanceDisplay(shell)
    return shell._performance_display
