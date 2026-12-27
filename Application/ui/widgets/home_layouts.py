"""How the application tiles are arranged on Home: one row, a grid or a carousel."""

import math

from PyQt6 import sip
from PyQt6.QtCore import QEasingCurve, QRect, QSize, Qt, QVariantAnimation
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLayout

from Application.core.home_profiles import CAROUSEL, GRID
from Application.ui.widgets.animated_button import AnimatedShellButton

SPACING = 35
MARGIN = AnimatedShellButton.ANIMATION_MARGIN
TILE = AnimatedShellButton.RESTING_SIZE
# Tried in this order until two rows fit.
GRID_SCALES = (1.0, 0.85, 0.7, 0.6)


class CarouselLayout(QLayout):
    """The selected tile large in the middle, the others beside it."""

    MOVE_MS = 180
    LARGEST = 1.6

    def __init__(self, parent=None):
        """Start with the first tile in the middle."""
        super().__init__(parent)
        self._items = []
        self._position = 0.0  # Index of the tile in the middle; between two tiles while moving.
        self.focus_scale = self.LARGEST
        self._movement = QVariantAnimation(self)
        self._movement.setDuration(self.MOVE_MS)
        self._movement.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._movement.valueChanged.connect(self._move_to)

    # What Qt needs from every layout.
    def addItem(self, item):
        """Add a tile at the end."""
        self._items.append(item)

    def count(self):
        """Number of tiles."""
        return len(self._items)

    def itemAt(self, index):
        """The item at an index, or None."""
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        """Remove and return the item at an index, or None."""
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def sizeHint(self):
        """As high as the large tile; the width is up to the screen."""
        width = round(TILE.width() * self.focus_scale) + 2 * MARGIN
        return QSize(width, round(TILE.height() * self.focus_scale) + 2 * MARGIN)

    def minimumSize(self):
        """The large tile always fits."""
        return self.sizeHint()

    def expandingDirections(self):
        """Use the full width."""
        return Qt.Orientation.Horizontal

    def setGeometry(self, rect):
        """Place the tiles in the given area."""
        super().setGeometry(rect)
        self._place()

    # The carousel itself.
    def set_room(self, height):
        """Fit the large tile into the height that is free on Home."""
        self.focus_scale = min(self.LARGEST, max(1.0, (height - 2 * MARGIN) / TILE.height()))
        self.invalidate()

    def current(self):
        """Index of the selected tile, also while it is still moving to the middle."""
        moving = self._movement.state() == QVariantAnimation.State.Running
        return round(self._movement.endValue() if moving else self._position)

    def select(self, index, animate=False):
        """Bring a tile to the middle."""
        if not 0 <= index < len(self._items) or (index == self.current() and animate):
            return
        self._movement.stop()
        if not animate:
            self._move_to(float(index))
            return
        self._movement.setStartValue(self._position)
        self._movement.setEndValue(float(index))
        self._movement.start()

    def _move_to(self, position):
        """Show the carousel at a position."""
        self._position = position
        self._place()

    def _scale(self, distance):
        """Size of a tile that is so many places away from the middle."""
        if distance < 1:
            return self.focus_scale - (self.focus_scale - 1) * distance
        return max(0.7, 1 - 0.12 * (distance - 1))

    def _offset(self, distance):
        """Distance in pixels from the middle of the screen to the middle of such a tile."""
        offset, width = 0.0, TILE.width()
        for step in range(math.ceil(distance)):
            whole = SPACING + width * (self._scale(step) + self._scale(step + 1)) / 2
            offset += whole * min(1.0, distance - step)
        return offset

    def _place(self):
        """Give every tile its size and place."""
        area = self.geometry()
        if area.isEmpty():
            return
        for index, item in enumerate(self._items):
            away = index - self._position
            scale = self._scale(abs(away))
            size = QSize(round(TILE.width() * scale), round(TILE.height() * scale))
            x = area.center().x() + math.copysign(self._offset(abs(away)), away) - size.width() / 2
            tile = item.widget()
            tile.set_scale(scale)
            tile.set_original_geometry(
                QRect(round(x), area.center().y() - size.height() // 2, size.width(), size.height())
            )


def replace_layout(container, kind):
    """Give the container of the tiles an empty layout of this kind and return it."""
    old = container.layout()
    if old is not None:
        sip.delete(old)  # A widget takes a new layout only when it has none.
    if kind == CAROUSEL:
        return CarouselLayout(container)
    layout = QGridLayout(container) if kind == GRID else QHBoxLayout(container)
    layout.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
    layout.setSpacing(SPACING)
    layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return layout


def grid_fit(width, height):
    """(tile scale, rows, columns) that fit into this area; tiles shrink a little to get two rows."""
    for scale in GRID_SCALES:
        rows = _fitting(height, TILE.height(), scale)
        if rows >= 2:
            break
    else:
        rows = 1
        scale = next((size for size in GRID_SCALES if TILE.height() * size + 2 * MARGIN <= height), GRID_SCALES[-1])
    return scale, rows, _fitting(width, TILE.width(), scale)


def _fitting(space, size, scale):
    """How many tiles of a size fit side by side, but at least one."""
    return max(1, int((space - 2 * MARGIN + SPACING * scale) // ((size + SPACING) * scale)))


def grid_columns(count, rows, columns):
    """Columns for so many tiles: two rows while they are wide enough, then a wide rectangle."""
    if rows < 2:
        return columns
    wanted = math.ceil(count / 2) if count <= 12 else math.ceil(math.sqrt(count * 1.8))
    return max(1, min(columns, max(wanted, math.ceil(count / rows))))

