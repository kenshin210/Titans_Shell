from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import QSizePolicy, QToolButton


class AnimatedShellButton(QToolButton):
    ANIMATION_MARGIN = 8
    SMALL_SIZE, RESTING_SIZE, LARGE_SIZE = QSize(210, 220), QSize(225, 235), QSize(235, 245)
    ICON_SIZE = QSize(115, 115)

    selected = pyqtSignal()  # got the focus

    def __init__(self, parent=None, enable_animations=True, enable_glitch=False, theme_color="#DC143C"):
        """Set up a fixed-size shell tile button with icon-above-text layout,
        storing the animation/glitch preferences and theme color used by the
        hover and click animations."""
        super().__init__(parent)
        self.enable_animations = enable_animations
        self.enable_glitch = enable_glitch
        self.theme_color = theme_color
        self.scale = None
        self.set_scale(1.0)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.original_rect = QRect()

    def sizeHint(self):
        """Return the preferred tile size, midway between the min and max animation sizes."""
        return self.RESTING_SIZE * self.scale

    def set_scale(self, scale):
        """Make the tile and its icon larger or smaller than usual."""
        if scale != self.scale:
            self.scale = scale
            self.setMinimumSize(self.SMALL_SIZE * scale)
            self.setMaximumSize(self.LARGE_SIZE * scale)
            self.setIconSize(self.ICON_SIZE * scale)

    def focusInEvent(self, event):
        """Tell the Home layout which tile is selected."""
        super().focusInEvent(event)
        self.selected.emit()

    def set_original_geometry(self, rect: QRect):
        """Record the button's resting geometry so hover/click animations can grow from and return to it."""
        self.original_rect = rect
        self.setGeometry(rect)

    def enterEvent(self, event):
        """On hover, animate the button to its enlarged size centered on the
        resting geometry, applying a small positional offset when the glitch
        effect is enabled."""
        super().enterEvent(event)
        if self.enable_animations and not self.original_rect.isEmpty():
            large = self.LARGE_SIZE * self.scale
            target_width, target_height = large.width(), large.height()
            center_x = self.original_rect.x() + self.original_rect.width() // 2
            center_y = self.original_rect.y() + self.original_rect.height() // 2
            glitch_x_offset = 3 if self.enable_glitch else 0
            glitch_y_offset = -2 if self.enable_glitch else 0
            self.animate_to(
                QRect(
                    center_x - target_width // 2 + glitch_x_offset,
                    center_y - target_height // 2 + glitch_y_offset,
                    target_width,
                    target_height,
                )
            )

    def leaveEvent(self, event):
        """When the pointer leaves, animate the button back to its resting geometry."""
        super().leaveEvent(event)
        if self.enable_animations and not self.original_rect.isEmpty():
            self.animate_to(self.original_rect)

    def animate_to(self, target_rect: QRect):
        """Animate the button geometry to target_rect over 120ms with an
        OutQuad easing, stopping any in-flight geometry animation first."""
        if hasattr(self, "anim") and self.anim.state() == QPropertyAnimation.State.Running:
            self.anim.stop()
        self.anim = QPropertyAnimation(self, b"geometry")
        self.anim.setDuration(120)
        self.anim.setEndValue(target_rect)
        self.anim.setEasingCurve(QEasingCurve.Type.OutQuad)
        self.anim.start()

    def play_click_animation(self, callback):
        """Play a brief shrink animation to give click feedback, invoking
        callback when it finishes; if animations are disabled, invoke the
        callback immediately."""
        if not self.enable_animations:
            callback()
            return

        self.click_anim = QPropertyAnimation(self, b"geometry")
        self.click_anim.setDuration(80)
        small = self.SMALL_SIZE * self.scale
        small_width, small_height = small.width(), small.height()
        center_x = self.original_rect.x() + self.original_rect.width() // 2
        center_y = self.original_rect.y() + self.original_rect.height() // 2
        glitch_x_offset = -4 if self.enable_glitch else 0
        glitch_y_offset = 4 if self.enable_glitch else 0
        self.click_anim.setEndValue(
            QRect(
                center_x - small_width // 2 + glitch_x_offset,
                center_y - small_height // 2 + glitch_y_offset,
                small_width,
                small_height,
            )
        )
        self.click_anim.setEasingCurve(QEasingCurve.Type.InQuad)
        self.click_anim.finished.connect(callback)
        self.click_anim.start()
