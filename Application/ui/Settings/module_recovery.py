"""Resilience helpers for settings modules."""

import hashlib
import traceback
from importlib import import_module

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from Application.ui.Settings.card_style import dress_page
from Application.ui.Settings.DebugLogging import record_debug_code


def settings_widget(module, name):
    """Resolve the widget inside the page's error boundary, not at panel import."""
    def build(*args, **kwargs):
        """Import the module and build the widget only when the page is created, so import errors hit the error boundary."""
        return getattr(import_module(module), name)(*args, **kwargs)
    return build


def build_settings_page(build_page, module_label, in_tab=False):
    """Build a settings page on the shared card or return an isolated diagnostic page."""
    try:
        page = build_page()
        if isinstance(page, QWidget):
            return dress_page(page, in_tab)
        raise TypeError(f"{module_label} returned {type(page).__name__}, not a QWidget")
    except Exception as error:
        return dress_page(build_settings_failure_page(module_label, error), in_tab)


def add_settings_tab(tab_widget, label, module_label, build_tab):
    """Add a nested settings tab or an isolated fallback for that tab."""
    tab_widget.addTab(build_settings_page(build_tab, module_label, in_tab=True), label)


def build_settings_failure_page(module_label, error, details=None):
    """Create the visible isolated fallback for a broken settings module."""
    if details is None:
        details = traceback.format_exc()
    digest = hashlib.sha256(
        f"{module_label}\n{type(error).__name__}: {error}\n{details}".encode("utf-8")
    ).hexdigest()[:10].upper()
    debug_code = record_debug_code(
        f"SETTINGS-{digest}",
        "Settings",
        f"Settings module '{module_label}' failed to load",
        details,
    )

    page = QWidget()
    layout = QVBoxLayout(page)
    layout.setContentsMargins(35, 35, 35, 35)
    layout.setSpacing(16)

    title = QLabel("Settings module unavailable")
    title.setStyleSheet("color: #FFFFFF; font-size: 24px; font-weight: bold;")
    layout.addWidget(title)

    message = QLabel(f"{module_label} could not be loaded.")
    message.setWordWrap(True)
    message.setStyleSheet("color: #BBBBBB; font-size: 16px;")
    layout.addWidget(message)

    code = QLabel(f"Debug code: {debug_code}")
    code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    code.setStyleSheet(
        "color: #FFFFFF; background: rgba(0, 0, 0, 120); "
        "border: 1px solid rgba(255, 255, 255, 50); "
        "border-radius: 8px; padding: 12px; font-family: monospace;"
    )
    layout.addWidget(code)
    reference = QLabel(
        "See documents/DEBUG_CODES.md for module locations and troubleshooting."
    )
    reference.setWordWrap(True)
    reference.setStyleSheet("color: #999999; font-size: 13px;")
    layout.addWidget(reference)
    layout.addStretch()
    return page
