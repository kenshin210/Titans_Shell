"""Persistence helpers for home-screen profiles and dashboard layouts."""

from Application.ui.Settings.DebugLogging import log_warning

# Arrangement of the tiles on Home.
ROW, GRID, CAROUSEL = LAYOUTS = ("Row", "Grid", "Carousel")


def home_layout(config):
    """The chosen arrangement of the tiles; anything unknown is the row."""
    layout = config.get("_home_layout", ROW)
    return layout if layout in LAYOUTS else ROW


def application_names(config):
    """List the application entry names in the shell config (non-underscore dict values)."""
    return [name for name, value in config.items() if not name.startswith("_") and isinstance(value, dict)]


def normalize_home_profiles(config, names=None):
    """Keep saved profile layouts valid as applications are added or removed."""
    names = application_names(config) if names is None else list(names)
    saved = config.get("_home_profiles")
    if not isinstance(saved, dict):
        saved = {}

    profiles = {}
    for profile_name, profile in saved.items():
        if not isinstance(profile_name, str) or not profile_name.strip() or not isinstance(profile, dict):
            continue
        order = profile.get("order", [])
        hidden = profile.get("hidden", [])
        if not isinstance(order, list):
            order = []
        if not isinstance(hidden, list):
            hidden = []
        ordered_names = [name for name in order if name in names]
        ordered_names.extend(name for name in names if name not in ordered_names)
        profiles[profile_name] = {
            "order": ordered_names,
            "hidden": [name for name in hidden if name in names],
        }

    if not profiles:
        profiles["Default"] = {"order": names, "hidden": []}
    elif "Default" not in profiles:
        profiles["Default"] = {"order": names, "hidden": []}

    active = config.get("_active_home_profile")
    if active not in profiles:
        active = "Default"
    config["_home_profiles"] = profiles
    config["_active_home_profile"] = active
    return profiles


def ordered_home_applications(config, names=None):
    """Return visible application names in the active profile's order."""
    profiles = normalize_home_profiles(config, names)
    profile = profiles[config["_active_home_profile"]]
    hidden = set(profile["hidden"])
    return [name for name in profile["order"] if name not in hidden]


def home_application_pages(config, grid_places=None):
    """Split the visible home-screen applications into pages.

    The carousel has no pages. A grid page never has more tiles than
    ``grid_places``, the number of tiles that fit on the screen.

    Uses the configured page size when paging is enabled, falling back to 6
    when the size is invalid, and returns at least one (possibly empty) page.
    """
    names = ordered_home_applications(config)
    layout = home_layout(config)
    places = grid_places if layout == GRID and grid_places else max(len(names), 30)
    if layout == CAROUSEL:
        return [names]
    if not config.get("_home_pages_enabled", True):
        return [names[index:index + places] for index in range(0, len(names), places)] or [[]]
    size = config.get("_home_page_size", 6)
    if not isinstance(size, int) or isinstance(size, bool) or not 1 <= size <= 30:
        log_warning(f"Invalid Home page size {size!r}; using 6.")
        size = 6
    size = min(size, places)
    return [names[index:index + size] for index in range(0, len(names), size)] or [[]]
