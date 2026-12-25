"""On-screen display program: performance figures and pop-ups above every app.

Started by ``Application.core.performance``. Reads one JSON object per line
from standard input and ends when that is closed, so it never outlives Titans:

    {"show": {options}, "fps_folder": "..."}   show the figures (null hides them)
    {"message": "...", "seconds": 7, "accent": "#RRGGBB"}   show a pop-up
"""

import json
import sys
import time
from html import escape
from pathlib import Path

from PyQt6.QtCore import QSocketNotifier, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from Application.core import system_metrics

MARGIN = 16
# A log that is not growing belongs to an app that stopped drawing.
FPS_STALE_SECONDS = 4


class FpsReader:
    """Reads the newest line of the newest MangoHud log."""

    def __init__(self, folder):
        """Remember the log folder ('' when FPS is not counted)."""
        self.folder = Path(folder) if folder else None

    def read(self):
        """Return (fps, frame time in ms), or None when nothing is being drawn."""
        if self.folder is None:
            return None
        try:
            newest = max(self.folder.glob("*.csv"), key=lambda path: path.stat().st_mtime)
            if time.time() - newest.stat().st_mtime > FPS_STALE_SECONDS:
                return None
            with newest.open("rb") as log:
                log.seek(max(0, newest.stat().st_size - 1024))
                lines = log.read().split(b"\n")
            # The last piece can be a line that is still being written.
            fps, frame_time = lines[-2].split(b",")[:2]
            return float(fps), float(frame_time)
        except (ValueError, IndexError, OSError):
            return None


def _gib(value):
    """Write a number of bytes as GiB."""
    return f"{value / 1024 ** 3:.1f}"


class Sampler:
    """Collects the chosen figures as (name, value) pairs."""

    def __init__(self):
        """Start with the counters needed to work out speeds and usage."""
        self.cpu = system_metrics.read_cpu_counters()
        self.network = (time.monotonic(), system_metrics.network_totals())

    def sample(self, metrics, fps_reader):
        """Read every chosen figure once; what a PC does not report is shown as '--'."""
        rows = []
        if "fps" in metrics:
            fps = fps_reader.read()
            rows.append(("FPS", f"{fps[0]:.0f}  {fps[1]:.1f} ms" if fps else "--"))
        gpu = system_metrics.gpu_info() or {} if {"gpu", "gpu_temp", "vram"} & set(metrics) else {}
        self._combine(rows, "GPU", metrics, "gpu", gpu.get("usage"), "gpu_temp", gpu.get("temperature"))
        if "vram" in metrics:
            used, total = gpu.get("memory_used"), gpu.get("memory_total")
            rows.append(("VRAM", f"{_gib(used)} / {_gib(total)} GB" if used is not None and total else "--"))
        if "cpu" in metrics or "cpu_temp" in metrics:
            current = system_metrics.read_cpu_counters()
            usage = system_metrics.cpu_percentages(self.cpu, current).get("cpu")
            self.cpu = current
            try:
                degrees = float(system_metrics.cpu_temperature().split()[0])
            except ValueError:
                degrees = None
            self._combine(rows, "CPU", metrics, "cpu", usage, "cpu_temp", degrees)
        if "ram" in metrics:
            memory = system_metrics.memory_info()
            rows.append(("RAM", f"{_gib(memory[1])} / {_gib(memory[0])} GB" if memory else "--"))
        if "network" in metrics:
            before, old = self.network
            now, new = time.monotonic(), system_metrics.network_totals()
            self.network = (now, new)
            if old and new and now > before:
                up, down = ((b - a) * 8 / 1e6 / (now - before) for a, b in zip(old, new))
                rows.append(("NET", f"↓ {max(down, 0):.1f}  ↑ {max(up, 0):.1f} Mb/s"))
            else:
                rows.append(("NET", "--"))
        if "time" in metrics:
            rows.append(("TIME", time.strftime("%H:%M")))
        return rows

    @staticmethod
    def _combine(rows, name, metrics, usage_key, usage, temperature_key, temperature):
        """Put usage and temperature of one part on one row."""
        parts = []
        if usage_key in metrics:
            parts.append("--" if usage is None else f"{usage:.0f}%")
        if temperature_key in metrics:
            parts.append("--" if temperature is None else f"{temperature:.0f}°C")
        if parts:
            rows.append((name, "  ".join(parts)))


class Panel(QWidget):
    """A box above every other window that never takes input or focus."""

    def __init__(self):
        """Create the window; it is placed when it is shown."""
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.BypassWindowManagerHint | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("Titans on-screen display")
        self.label = QLabel()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.label)

    def place(self, position):
        """Fit the box to its text and put it at a corner, or at the top centre."""
        self.label.adjustSize()
        self.resize(self.label.sizeHint())
        area = QApplication.primaryScreen().geometry()
        x = area.center().x() - self.width() // 2
        if "left" in position:
            x = area.left() + MARGIN
        elif "right" in position:
            x = area.right() - self.width() - MARGIN
        y = area.bottom() - self.height() - MARGIN if "Bottom" in position else area.top() + MARGIN
        self.move(x, y)
        self.show()
        self.raise_()


class Display:
    """Shows what the shell asks for."""

    def __init__(self):
        """Create both boxes and start listening to the shell."""
        self.figures, self.popup = Panel(), Panel()
        self.options = None
        self.fps_reader = FpsReader("")
        self.sampler = Sampler()
        self.timer = QTimer()
        self.timer.timeout.connect(self.update)
        self.popup_timer = QTimer()
        self.popup_timer.setSingleShot(True)
        self.popup_timer.timeout.connect(self.popup.hide)
        self.buffer = b""
        self.notifier = QSocketNotifier(sys.stdin.fileno(), QSocketNotifier.Type.Read)
        self.notifier.activated.connect(self.read)

    def read(self):
        """Handle every complete line from the shell."""
        data = sys.stdin.buffer.raw.read(65536)
        if not data:
            self.notifier.setEnabled(False)
            QApplication.quit()
            return
        *lines, self.buffer = (self.buffer + data).split(b"\n")
        for line in lines:
            message = json.loads(line)
            if "message" in message:
                self.show_popup(message)
            if "show" in message:
                self.show_figures(message)

    def show_popup(self, message):
        """Show a pop-up for a while."""
        self.popup.label.setWordWrap(True)
        self.popup.label.setTextFormat(Qt.TextFormat.PlainText)
        self.popup.label.setFixedWidth(min(760, QApplication.primaryScreen().geometry().width() - 2 * MARGIN))
        self.popup.label.setStyleSheet(
            "background-color: rgba(22, 22, 22, 235); color: #FFFFFF; font-size: 20px;"
            f"border: 2px solid {message['accent']}; border-radius: 12px; padding: 16px 22px;"
        )
        self.popup.label.setText(message["message"])
        self.popup.label.setFixedHeight(self.popup.label.heightForWidth(self.popup.label.width()))
        self.popup.place("Top")
        self.popup_timer.start(int(message["seconds"] * 1000))

    def show_figures(self, message):
        """Show the figures with new settings, or hide them."""
        self.options = message["show"]
        if self.options is None or not self.options["metrics"]:
            self.timer.stop()
            self.figures.hide()
            return
        self.fps_reader = FpsReader(message["fps_folder"])
        size = self.options["size"] / 100
        self.figures.label.setTextFormat(Qt.TextFormat.RichText)
        self.figures.label.setStyleSheet(
            f"background-color: rgba(0, 0, 0, {round(self.options['opacity'] * 2.55)}); color: #FFFFFF;"
            f"font-family: monospace; font-weight: bold; font-size: {round(20 * size)}px;"
            f"border-radius: {round(8 * size)}px; padding: {round(8 * size)}px {round(12 * size)}px;"
        )
        self.update()
        self.timer.start(self.options["interval"])

    def update(self):
        """Read and draw the figures once."""
        rows = [
            (f'<span style="color:{self.options["accent"]}">{name}</span>', escape(value).replace(" ", "&nbsp;"))
            for name, value in self.sampler.sample(self.options["metrics"], self.fps_reader)
        ]
        if self.options["layout"] == "One line":
            text = "&nbsp;&nbsp;&nbsp;".join(f"{name}&nbsp;{value}" for name, value in rows)
        else:
            text = "<table cellspacing='0'>" + "".join(
                f"<tr><td>{name}&nbsp;&nbsp;</td><td align='right'>{value}</td></tr>" for name, value in rows
            ) + "</table>"
        self.figures.label.setText(text)
        self.figures.place(self.options["position"])


def main():
    """Run the on-screen display until the shell closes it."""
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    display = Display()
    app.exec()
    display.notifier.setEnabled(False)


if __name__ == "__main__":
    main()
