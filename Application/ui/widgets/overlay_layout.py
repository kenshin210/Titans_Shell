"""Size, position and transparency of the Control Centre and Quick Settings."""

import re

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QHBoxLayout

SIZE_RANGE = (60, 160)
OPACITY_RANGE = (30, 100)
DIM_RANGE = (0, 90)
# name -> (horizontal, vertical); 0 = start, 1 = middle, 2 = end
POSITIONS = {
    "Centre": (1, 1), "Top": (1, 0), "Bottom": (1, 2), "Left": (0, 1), "Right": (2, 1),
    "Top left": (0, 0), "Top right": (2, 0), "Bottom left": (0, 2), "Bottom right": (2, 2),
}
OVERLAYS = {"control_centre": "Control Centre", "quick_settings": "Quick Settings"}
_PX_RE = re.compile(r"(?<![\w.])(\d+)px")


def _number(config, key, default, limits):
    """Read a whole number setting, kept inside its limits."""
    value = config.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        value = default
    return max(limits[0], min(limits[1], value))


class OverlayLayout:
    """The saved look of one overlay (``control_centre`` or ``quick_settings``)."""

    def __init__(self, config, name):
        """Read the settings; invalid values fall back to the normal look."""
        self.size = _number(config, f"_{name}_size", 100, SIZE_RANGE)
        self.opacity = _number(config, f"_{name}_opacity", 94, OPACITY_RANGE)
        self.dim = _number(config, f"_{name}_dim", 0, DIM_RANGE)
        position = config.get(f"_{name}_position", "Centre")
        self.position = position if position in POSITIONS else "Centre"

    def px(self, value):
        """Scale a length."""
        return max(1, round(value * self.size / 100))

    def scale_css(self, stylesheet):
        """Scale every length in a stylesheet."""
        return _PX_RE.sub(lambda match: f"{self.px(int(match.group(1)))}px", stylesheet)

    def surface(self, high_contrast):
        """Return the card colour at the chosen transparency."""
        if high_contrast:
            return "#000000"
        return f"rgba(22, 22, 22, {round(self.opacity * 2.55)})"

    def backdrop(self):
        """Return the colour laid over whatever is behind the card."""
        # Fully transparent areas would let mouse clicks through to the app behind.
        return QColor(0, 0, 0, max(1, round(self.dim * 2.55)))

    def place(self, root, card, max_width):
        """Put the card into the overlay's vertical root layout at the chosen position."""
        horizontal, vertical = POSITIONS[self.position]
        margin = self.px(30)
        root.setContentsMargins(margin, margin, margin, margin)
        card.setMaximumWidth(self.px(max_width))
        row = QHBoxLayout()
        if horizontal:
            row.addStretch()
        row.addWidget(card, stretch=1000)
        if horizontal < 2:
            row.addStretch()
        # The factor keeps a tall window from stretching the card instead.
        if vertical:
            root.addStretch(1)
        root.addLayout(row)
        if vertical < 2:
            root.addStretch(1)


class BackdropMixin:
    """Paints the darkening; Qt ignores a stylesheet background on a see-through window."""

    def paintEvent(self, event):
        """Lay the backdrop colour over whatever is behind the window."""
        painter = QPainter(self)
        painter.fillRect(event.rect(), self.look.backdrop())
        painter.end()


def cover(overlay, shell):
    """Lay an overlay over the shell window, or over the whole screen above a running app."""
    if shell.isVisible():
        overlay.setGeometry(shell.rect())
    else:
        screen = shell.screen()
        if screen is not None:
            overlay.setGeometry(screen.geometry())
        overlay.setWindowState(overlay.windowState() | Qt.WindowState.WindowFullScreen)
