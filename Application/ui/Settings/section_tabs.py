"""Named tabs inside the settings sections, shared by the Basic and Advanced menus."""

# Tabs only one of the menus has -> the section to show in the other menu.
_PARENTS = {"jellyfin_audio": "applications"}


class SectionTabsMixin:
    """Remember which tab of which section has a name, so it can be opened by name.

    The host has ``section_keys``, ``pages`` (one page per section) and
    ``switch_tab``. ``current_section`` is the name of the visible tab, or of
    the section when the tab has no name of its own.
    """

    def init_section_tabs(self):
        """Prepare the lookup; call before the pages are built."""
        self._section_tabs = {}

    def add_section_tabs(self, section, tabs, keys):
        """Register the tab widget of a section and the name (or None) of each tab."""
        self._section_tabs[section] = (tabs, list(keys))
        tabs.currentChanged.connect(lambda _index: self.sync_current_section())

    def sync_current_section(self):
        """Update ``current_section`` from the visible section and tab."""
        if self.pages.count() != len(self.section_keys):
            return  # Still building.
        section = self.section_keys[self.pages.currentIndex()]
        tabs, keys = self._section_tabs.get(section, (None, ()))
        index = tabs.currentIndex() if tabs is not None else -1
        self.current_section = (keys[index] if 0 <= index < len(keys) else None) or section

    def open_named_section(self, name):
        """Show the section or the tab called ``name``; unknown names open General."""
        for section, (tabs, keys) in self._section_tabs.items():
            if name in keys:
                tabs.setCurrentIndex(keys.index(name))
                self.switch_tab(self.section_keys.index(section))
                return
        name = _PARENTS.get(name, name)
        self.switch_tab(self.section_keys.index(name if name in self.section_keys else "general"))
