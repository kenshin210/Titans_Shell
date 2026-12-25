"""One card look shared by every settings page.

``dress_page`` is called for each page as it is added to the settings menu, so
a new page gets the card, readable text and matching controls on its own.
Styles a page sets itself still win over the ones here.
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from Application.core import button_style

CARD_NAME = "settingsCard"
# The small cards inside a page; a page named like this is not a page card itself.
_INNER_CARD = "soundDisplayCard"
CARD_MARGIN = 35
# A tabbed page lies on the tab pane, a second dark layer. A page without tabs
# needs a stronger shade to end up the same colour.
_ALPHA_IN_TAB = 200
_ALPHA_ALONE = 247

TITLE_STYLE = "color: #FFFFFF; font-size: 24px; font-weight: bold; border: none;"
SECTION_STYLE = "color: #FFFFFF; font-size: 18px; font-weight: bold; border: none;"
HINT_STYLE = "color: #AAAAAA; font-size: 14px; border: none;"


def control_stylesheet():
    """Return the colours of labels, buttons, fields and lists on a settings card."""
    accent = button_style.accent()
    return f"""
        QLabel {{ color: #DDDDDD; font-size: 14px; background: transparent; }}
        QLabel#soundDisplayTitle {{ {TITLE_STYLE} }}
        QLabel#soundDisplaySectionTitle {{ {SECTION_STYLE} }}
        QLabel#soundDisplayDescription, QLabel#soundDisplayStatus {{ {HINT_STYLE} }}
        QCheckBox, QRadioButton {{
            color: #FFFFFF; font-size: 15px; spacing: 10px; background: transparent;
        }}
        QCheckBox::indicator, QRadioButton::indicator {{
            width: 18px; height: 18px; border: 2px solid rgba(255, 255, 255, 140);
            border-radius: 5px; background-color: rgba(0, 0, 0, 90);
        }}
        QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
            background-color: {accent}; border-color: #FFFFFF;
        }}
        QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{
            border-color: rgba(255, 255, 255, 50);
        }}
        QCheckBox:disabled, QRadioButton:disabled {{ color: rgba(255, 255, 255, 100); }}
        QPushButton {{
            background-color: rgba(35, 35, 35, 160); color: #FFFFFF;
            padding: 10px 20px; border: 2px solid rgba(255, 255, 255, 30);
            border-radius: 12px; font-size: 14px; font-weight: bold;
        }}
        QPushButton:hover, QPushButton:focus {{
            background-color: rgba(60, 60, 60, 210); border: 2px solid {accent};
        }}
        QPushButton:checked {{ background-color: {accent}; border: 2px solid {accent}; }}
        QPushButton:disabled {{
            color: rgba(255, 255, 255, 80); background-color: rgba(35, 35, 35, 80);
            border: 2px solid rgba(255, 255, 255, 15);
        }}
        QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QKeySequenceEdit {{
            background-color: rgba(40, 40, 40, 220); color: #FFFFFF; font-size: 14px;
            padding: 8px 10px; border: 1px solid rgba(255, 255, 255, 35); border-radius: 6px;
        }}
        QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
            border: 1px solid {accent};
        }}
        QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
            color: rgba(255, 255, 255, 100); background-color: rgba(40, 40, 40, 100);
        }}
        QComboBox QAbstractItemView {{
            background-color: #282828; color: #FFFFFF; selection-background-color: {accent};
        }}
        QListWidget {{
            background-color: rgba(30, 30, 30, 200); color: #FFFFFF; font-size: 14px;
            border: 1px solid rgba(255, 255, 255, 30); border-radius: 8px; padding: 6px;
        }}
        QListWidget::item {{ padding: 8px; }}
        QListWidget::item:selected {{ background-color: {accent}; color: #FFFFFF; }}
        QSlider::groove:horizontal {{
            height: 6px; background: rgba(255, 255, 255, 45); border-radius: 3px;
        }}
        QSlider::handle:horizontal {{
            width: 16px; margin: -5px 0; background: {accent}; border-radius: 8px;
        }}
        QSlider::handle:horizontal:disabled {{ background: rgba(255, 255, 255, 60); }}
        QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
    """


def _card_rule(name, in_tab):
    """Return the rule that draws the card behind a page."""
    alpha = _ALPHA_IN_TAB if in_tab else _ALPHA_ALONE
    return f"""
        QWidget#{name} {{
            background-color: rgba(22, 22, 22, {alpha});
            border: 1px solid rgba(255, 255, 255, 30);
            border-radius: 14px;
        }}
    """


def _draws_own_card(page):
    """Tell whether a page already is a card, going by its object name."""
    name = page.objectName()
    return name == "aboutDevicePage" or (name.endswith("Card") and name != _INNER_CARD)


def _only_tabs(page):
    """Return the tab widget when a page is nothing but a frame around tabs."""
    layout = page.layout()
    if layout is None or layout.count() != 1:
        return None
    widget = layout.itemAt(0).widget()
    return widget if isinstance(widget, QTabWidget) else None


def dress_page(page, in_tab=False):
    """Give a settings page the shared card and control colours; returns the page to add."""
    if isinstance(page, QTabWidget):
        return page
    if _only_tabs(page) is not None:
        page.layout().setContentsMargins(0, 0, 0, 0)
        return page
    if _draws_own_card(page):
        page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # The page's own rules stay after the shared ones, the card shade comes last.
        page.setStyleSheet(
            control_stylesheet() + page.styleSheet() + _card_rule(page.objectName(), in_tab)
        )
        return page
    card = QWidget()
    card.setObjectName(CARD_NAME)
    card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    card.setStyleSheet(control_stylesheet() + _card_rule(CARD_NAME, in_tab))
    outer = QVBoxLayout(card)
    outer.setContentsMargins(CARD_MARGIN, CARD_MARGIN, CARD_MARGIN, CARD_MARGIN)
    if page.layout() is not None:
        page.layout().setContentsMargins(0, 0, 0, 0)
    outer.addWidget(page)
    return card
