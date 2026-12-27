"""Controller handling for standard Qt widgets, so every screen is usable without a mouse."""

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractScrollArea,
    QAbstractSlider,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLineEdit,
    QMenu,
    QTabBar,
    QTabWidget,
)

from Application.ui.dialogs.on_screen_keyboard import OnScreenKeyboard, focused_text_field

POPUP_KEYS = {
    "up": Qt.Key.Key_Up,
    "down": Qt.Key.Key_Down,
    "select": Qt.Key.Key_Return,
    "back": Qt.Key.Key_Escape,
}


def _send_key(target, key):
    """Send a synthetic key press and release to the target widget."""
    for event_type in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(target, QKeyEvent(event_type, key, Qt.KeyboardModifier.NoModifier))


def handle_popup_input(action, ignore=None):
    """Drive an open combo box list or context menu. Returns True when consumed."""
    popup = QApplication.activePopupWidget()
    if popup is None or popup is ignore:
        return False
    key = POPUP_KEYS.get(action)
    if key is None:
        return True
    target = popup
    if not isinstance(popup, QMenu):
        views = popup.findChildren(QAbstractItemView)
        if views:
            target = views[0]
    _send_key(target, key)
    return True


def handle_modal_input(action):
    """Let a modal dialog handle controller actions itself, or fall back to focus movement."""
    dialog = QApplication.activeModalWidget()
    if dialog is None:
        return False
    handler = getattr(dialog, "handle_controller_action", None)
    if callable(handler):
        return bool(handler(action))
    if action == "up":
        dialog.focusPreviousChild()
        return True
    if action == "down":
        dialog.focusNextChild()
        return True
    return False


def handle_home_navigation(shell, action):
    """Navigate the home screen by row while retaining a horizontal cycle."""
    if action not in ("up", "down", "left", "right"):
        return False
    if shell.home_tabs.currentWidget() is not shell.home_tab:
        return False

    def available(widget):
        """True when the widget is visible, enabled and focusable."""
        return (
            widget is not None
            and widget.isVisible()
            and widget.isEnabled()
            and bool(widget.focusPolicy() & Qt.FocusPolicy.TabFocus)
        )

    tiles = [
        shell.apps_layout.itemAt(index).widget()
        for index in range(shell.apps_layout.count())
    ]
    tiles = [tile for tile in tiles if available(tile)]
    power = [shell.power_btn] if available(shell.power_btn) else []
    weather = shell.weather_label if available(shell.weather_label) else None
    clock = shell.clock_label if available(shell.clock_label) else None
    cast_label = getattr(shell, "cast_label", None)
    cast = cast_label if available(cast_label) else None
    settings = shell.config_btn if available(shell.config_btn) else None
    column = [widget for widget in (weather, clock, cast) if widget is not None]
    bottom = column + ([settings] if settings is not None else [])
    sequence = power + tiles + bottom
    focused = QApplication.focusWidget()
    if focused is None and tiles:
        tiles[0].setFocus()  # Nothing is selected: start at the tiles.
        return True
    if focused not in sequence:
        return False

    if action in ("left", "right"):
        direction = 1 if action == "right" else -1
        if tiles and (
            (focused is tiles[-1] and direction == 1)
            or (focused is tiles[0] and direction == -1)
        ):
            change_page = getattr(shell, "change_home_page", None)
            if callable(change_page) and change_page(direction):
                return True
        sequence[(sequence.index(focused) + direction) % len(sequence)].setFocus()
        return True

    def nearest_horizontal(candidates):
        """Pick the candidate horizontally closest to the focused widget."""
        x = focused.mapToGlobal(focused.rect().center()).x()
        return min(candidates, key=lambda widget: abs(widget.mapToGlobal(widget.rect().center()).x() - x))

    def rows_beside(direction):
        """The tiles of the next row above (-1) or below (1) the focused tile of a grid."""
        middle = focused.geometry().center().y()
        beside = [tile for tile in tiles
                  if (tile.geometry().center().y() - middle) * direction > tile.height() / 2]
        nearest = min((abs(tile.geometry().center().y() - middle) for tile in beside), default=0)
        return [tile for tile in beside if abs(tile.geometry().center().y() - middle) < nearest + tile.height() / 2]

    def entrance(upwards):
        """The tiles to choose from when coming from above or below them."""
        current = getattr(shell.apps_layout, "current", None)
        if current is not None:  # The carousel goes on where it was.
            return [tile for tile in tiles if shell.apps_layout.indexOf(tile) == current()] or tiles
        if not upwards or not tiles:
            return tiles
        lowest = max(tile.geometry().center().y() for tile in tiles)
        return [tile for tile in tiles if lowest - tile.geometry().center().y() < tile.height() / 2]

    if focused in column and (
        (action == "down" and focused is not column[-1])
        or (action == "up" and focused is not column[0])
    ):
        target = column[column.index(focused) + (1 if action == "down" else -1)]
    elif focused in power:
        candidates = entrance(upwards=False) or bottom
        target = nearest_horizontal(candidates) if action == "down" and candidates else None
    elif focused in tiles:
        first_bottom = column[0] if column else None
        candidates = rows_beside(-1 if action == "up" else 1) or (power if action == "up" else [
            widget for widget in (first_bottom, settings) if widget is not None
        ])
        target = nearest_horizontal(candidates) if candidates else None
    else:
        candidates = entrance(upwards=True) or power
        target = nearest_horizontal(candidates) if action == "up" and candidates else None
    if target is not None:
        target.setFocus()
    return True


def handle_settings_navigation(settings, action):
    """Keep sidebar navigation separate from controls on the selected page."""
    focused = QApplication.focusWidget()
    sidebar = [*settings.nav_buttons, settings.mode_toggle_btn, settings.back_btn]
    if focused in sidebar:
        index = sidebar.index(focused)
        if action in ("up", "down"):
            index = max(0, min(len(sidebar) - 1, index + (1 if action == "down" else -1)))
            sidebar[index].setFocus()
            if index < len(settings.nav_buttons):
                settings.switch_tab(index)
            return True
        if action == "right":
            page = settings.pages.currentWidget()
            if isinstance(page, QTabWidget) and page.count() > 1:
                page.tabBar().setFocus()
                return True
            widget = page
            while True:
                widget = widget.nextInFocusChain()
                if widget is page:
                    break
                if (
                    page.isAncestorOf(widget)
                    and widget.isVisibleTo(page)
                    and widget.isEnabled()
                    and widget.focusPolicy() & Qt.FocusPolicy.TabFocus
                    and not isinstance(widget, QTabBar)
                ):
                    widget.setFocus()
                    if QApplication.focusWidget() is not focused:
                        break
            return True
    elif focused is not None and settings.pages.isAncestorOf(focused):
        if action in ("left", "right", "up", "down") and handle_focused_widget_input(action):
            return True
        if action in ("left", "back"):
            settings.focus_current_menu_item()
            return True
        if action in ("up", "down", "right"):
            page = settings.pages.currentWidget()
            widget = focused
            while True:
                widget = widget.previousInFocusChain() if action == "up" else widget.nextInFocusChain()
                if widget is focused:
                    break
                if (
                    page.isAncestorOf(widget)
                    and widget.isVisibleTo(page)
                    and widget.isEnabled()
                    and widget.focusPolicy() & Qt.FocusPolicy.TabFocus
                ):
                    widget.setFocus()
                    if QApplication.focusWidget() is not focused:
                        break
            return True
    return False


def _move_in_view(view, step):
    """Move the current row; False when already at the edge so focus can move on."""
    model = view.model()
    if model is None or model.rowCount() == 0:
        return False
    current = view.currentIndex()
    if not current.isValid():
        view.setCurrentIndex(model.index(0, 0))
        return True
    row = current.row() + step
    if row < 0 or row >= model.rowCount():
        return False
    view.setCurrentIndex(model.index(row, current.column()))
    view.scrollTo(view.currentIndex())
    return True


def handle_focused_widget_input(action):
    """Controller behaviour for the focused widget. Returns True when it consumed the action."""
    widget = QApplication.focusWidget()
    if widget is None:
        return False

    if isinstance(widget, QTabBar) and action in ("left", "right"):
        key = Qt.Key.Key_Left if action == "left" else Qt.Key.Key_Right
        _send_key(widget, key)
        return True

    # Item views live inside a scroll-area viewport, so the focus widget is the view itself.
    if isinstance(widget, QAbstractItemView):
        if action in ("up", "down"):
            return _move_in_view(widget, -1 if action == "up" else 1)
        if action == "select":
            index = widget.currentIndex()
            if index.isValid():
                widget.activated.emit(index)
                return True
        return False

    if isinstance(widget, QAbstractSlider):
        if action in ("left", "right"):
            widget.setValue(widget.value() + (widget.singleStep() or 1) * (1 if action == "right" else -1))
            return True
        return False

    if isinstance(widget, QAbstractSpinBox):
        if action in ("left", "right"):
            widget.stepBy(1 if action == "right" else -1)
            return True
        return False

    if isinstance(widget, QComboBox):
        if action == "select":
            widget.showPopup()
            return True
        if action in ("left", "right"):
            count = widget.count()
            if count:
                widget.setCurrentIndex((widget.currentIndex() + (1 if action == "right" else -1)) % count)
                return True
        return False

    if isinstance(widget, QAbstractButton):
        if action == "select":
            widget.click()
            return True
        return False

    field = focused_text_field()
    if field is not None and action == "select":
        _, accepted = OnScreenKeyboard.get_text(
            field.window(),
            field.placeholderText() or "Enter text",
            field.text(),
            field.echoMode() != QLineEdit.EchoMode.Normal,
            target_field=field,
        )
        return True

    if isinstance(widget, QAbstractScrollArea) and action in ("up", "down"):
        bar = widget.verticalScrollBar()
        if bar.maximum() > bar.minimum():
            before = bar.value()
            bar.setValue(before + (bar.singleStep() * 3) * (1 if action == "down" else -1))
            return bar.value() != before
    return False
