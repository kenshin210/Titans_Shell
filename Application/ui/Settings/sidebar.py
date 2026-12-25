"""Scrolling list of section buttons for the settings side menu."""

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QFrame, QScrollArea, QVBoxLayout, QWidget


class SidebarNav(QScrollArea):
    """Keeps every section reachable on small screens by following the focused button."""

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        content.setObjectName("sidebarContent")
        content.setStyleSheet("QWidget#sidebarContent { background: transparent; }")
        self._buttons = QVBoxLayout(content)
        self._buttons.setContentsMargins(0, 0, 0, 0)
        self._buttons.setSpacing(8)
        self._buttons.addStretch()
        self.setWidget(content)

    def add_button(self, button):
        """Append a section button."""
        self._buttons.insertWidget(self._buttons.count() - 1, button)
        button.installEventFilter(self)

    def eventFilter(self, watched, event):
        """Scroll to a button when it gets the focus."""
        if event.type() == QEvent.Type.FocusIn:
            self.ensureWidgetVisible(watched, 0, 60)
        return super().eventFilter(watched, event)
