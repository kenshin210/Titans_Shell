"""Export the look of Titans as one file, and take over the look from such a file.

A .titanstheme file is a ZIP archive with theme.json (colours, tile style, sound)
and at most one background video, one navigation sound and one keyboard picture.
Theme files come from other people. So only known entries are read, every value
is checked against what Titans itself offers, media must really be of the kind
its name says, and nothing in the file can name a place on this PC.
"""

import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from PyQt6.QtGui import QColor

from Application.core import button_style, corner_style
from Application.core.config import DEFAULT_CONFIG
from Application.core.sound import BUILTIN_SOUNDS, CUSTOM_CHOICE

EXTENSION = ".titanstheme"
FORMAT = 1
MAX_SETTINGS_BYTES = 64 * 1024
MAX_NAME_LENGTH = 40
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
_NOT_IN_NAMES = re.compile(r"[^\w '!.,()+-]")

# Name in theme.json -> setting.
COLORS = {
    "terminal_text": "_terminal_text_color",
    "startup_background": "_startup_background_color",
    "keyboard_background": "_keyboard_background_color",
    "keyboard_key": "_keyboard_key_color",
    "keyboard_special_key": "_keyboard_special_key_color",
    "keyboard_key_text": "_keyboard_key_text_color",
}
_MP4, _MATROSKA = (4, b"ftyp"), (0, b"\x1a\x45\xdf\xa3")
# Kind of media -> (setting, largest size, {extension: (offset, first bytes) of a real file}).
MEDIA = {
    "background": ("_background_path", 1024 ** 3, {
        ".mp4": (_MP4,), ".m4v": (_MP4,), ".mov": (_MP4,), ".mkv": (_MATROSKA,), ".webm": (_MATROSKA,),
        ".avi": ((8, b"AVI "),),
    }),
    "sound": ("_nav_sound_custom_path", 20 * 1024 ** 2, {
        ".wav": ((8, b"WAVE"),), ".ogg": ((0, b"OggS"),), ".flac": ((0, b"fLaC"),),
        ".mp3": ((0, b"ID3"), (0, b"\xff\xfb"), (0, b"\xff\xf3"), (0, b"\xff\xf2"), (0, b"\xff\xfa")),
    }),
    "keyboard": ("_keyboard_background_image", 50 * 1024 ** 2, {
        ".png": ((0, b"\x89PNG"),), ".jpg": ((0, b"\xff\xd8\xff"),), ".jpeg": ((0, b"\xff\xd8\xff"),),
        ".bmp": ((0, b"BM"),), ".webp": ((8, b"WEBP"),),
    }),
}
MEDIA_LABELS = {"background": "background video", "sound": "navigation sound", "keyboard": "keyboard picture"}
# Everything a theme can change; kept before an import, to be able to go back.
SETTINGS = (
    "_theme", "_custom_colors", "_button_shape", "_button_style", "_corner_style", "_enable_glitch",
    "_nav_sound_choice", "_keyboard_background_opacity",
    *COLORS.values(), *(setting for setting, _size, _kinds in MEDIA.values()),
)
BEFORE_IMPORT = "_theme_before_import"


class ThemeError(RuntimeError):
    """The theme cannot be exported or imported; the text is for the user."""


def themes_folder():
    """Where the media of imported themes are kept."""
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "titans-shell" / "themes"


def theme_names(config):
    """The accent colours to choose from: those of Titans, then those of imported themes."""
    builtin = list(DEFAULT_CONFIG["_custom_colors"])
    current = config.get("_custom_colors")
    others = [name for name in current if name not in builtin and name != "Netflix Red"] if isinstance(current, dict) else []
    return builtin + others


def clean_name(name):
    """A theme name without anything that is not text."""
    return " ".join(_NOT_IN_NAMES.sub(" ", str(name)).split()).strip(" .")[:MAX_NAME_LENGTH].strip()


def _is_kind(extension, start, kinds):
    """True when the first bytes of a file fit its extension."""
    return any(start[offset:offset + len(mark)] == mark for offset, mark in kinds.get(extension, ()))


# --------------------------------------------------------------------- export
def describe(config, name):
    """The content of theme.json for the current look."""
    def color(value, default):
        """A colour as #rrggbb."""
        chosen = QColor(value) if isinstance(value, str) else QColor()
        return (chosen if chosen.isValid() else QColor(default)).name()

    accents = config.get("_custom_colors") or {}
    style = button_style.normalize_style(config.get("_button_style"))
    data = {
        "format": FORMAT,
        "name": name,
        "colors": {
            "accent": color(accents.get(config.get("_theme")), "#DC143C"),
            **{key: color(config.get(setting), DEFAULT_CONFIG[setting]) for key, setting in COLORS.items()},
        },
        "keyboard_opacity": config.get("_keyboard_background_opacity", 96),
        "tiles": {
            "shape": config.get("_button_shape", "Rounded Square"),
            "corners": config.get("_corner_style", corner_style.ROUNDED),
            "glitch": bool(config.get("_enable_glitch", False)),
            **style,
        },
    }
    sound = config.get("_nav_sound_choice", "Tick")
    if sound in BUILTIN_SOUNDS:
        data["sound"] = sound
    return data


def export_theme(config, name, target, include_media=True):
    """Write the current look to ``target``. Returns the media that could not be included."""
    name, target = clean_name(name), Path(target)
    if not name:
        raise ThemeError("Give the theme a name.")
    left_out, temporary = [], None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".titanstheme-", delete=False) as file:
            temporary = Path(file.name)
            with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("theme.json", json.dumps(describe(config, name), indent=2))
                for kind, (setting, limit, kinds) in MEDIA.items():
                    path = Path(str(config.get(setting) or ""))
                    if kind == "sound" and config.get("_nav_sound_choice") != CUSTOM_CHOICE:
                        continue
                    if not include_media or not path.is_file():
                        continue
                    with path.open("rb") as media:
                        fits = _is_kind(path.suffix.lower(), media.read(16), kinds) and path.stat().st_size <= limit
                    if fits:  # Media are compressed already.
                        archive.write(path, kind + path.suffix.lower(), zipfile.ZIP_STORED)
                    else:
                        left_out.append(MEDIA_LABELS[kind])
        temporary.chmod(0o644)
        temporary.replace(target)
    except OSError as error:
        raise ThemeError(f"The theme could not be saved: {error.strerror or error}") from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return left_out


# --------------------------------------------------------------------- import
def _choice(value, allowed, what):
    """A value that must be one of those Titans offers."""
    if not isinstance(value, (str, int)) or isinstance(value, bool) or value not in allowed:
        raise ThemeError(f"The theme has an unknown {what}.")
    return value


def _check(data):
    """The settings of a theme.json, after checking every value."""
    if not isinstance(data, dict) or not isinstance(data.get("format"), int):
        raise ThemeError("This is not a Titans theme.")
    if data["format"] > FORMAT:
        raise ThemeError("This theme was made with a newer version of Titans. Update Titans first.")
    colors, tiles, opacity = data.get("colors"), data.get("tiles"), data.get("keyboard_opacity")
    if not isinstance(colors, dict) or not isinstance(tiles, dict):
        raise ThemeError("The theme is incomplete.")
    for name in ("accent", *COLORS):
        if not isinstance(colors.get(name), str) or not _COLOR.fullmatch(colors[name]):
            raise ThemeError("The theme has an invalid color.")
    if not isinstance(opacity, int) or isinstance(opacity, bool) or not 0 <= opacity <= 100:
        raise ThemeError("The theme has an invalid keyboard opacity.")
    if not isinstance(tiles.get("glitch"), bool):
        raise ThemeError("The theme is incomplete.")
    settings = {
        **{setting: colors[name] for name, setting in COLORS.items()},
        "_keyboard_background_opacity": opacity,
        "_button_shape": _choice(tiles.get("shape"), button_style.SHAPES, "tile shape"),
        "_corner_style": _choice(tiles.get("corners"), corner_style.CORNER_STYLES, "corner style"),
        "_enable_glitch": tiles["glitch"],
        "_button_style": {
            "border_width": _choice(tiles.get("border_width"), button_style.BORDER_WIDTHS, "border width"),
            "border_color": _choice(tiles.get("border_color"), button_style.BORDER_COLORS, "border color"),
            "fill": _choice(tiles.get("fill"), button_style.FILLS, "tile fill"),
            "hover": _choice(tiles.get("hover"), button_style.HOVERS, "hover effect"),
        },
        "_keyboard_background_image": "",
    }
    if "sound" in data:
        settings["_nav_sound_choice"] = _choice(data["sound"], BUILTIN_SOUNDS, "sound")
    return settings


class ThemeFile:
    """A checked theme file. Creating it raises ThemeError when the file is not usable."""

    def __init__(self, path):
        """Read and check everything but the content of the media."""
        self.path = Path(path)
        try:
            with zipfile.ZipFile(self.path) as archive:
                entries = {}
                for info in archive.infolist():
                    if info.filename in entries or info.flag_bits & 1:
                        raise ThemeError("The theme file is damaged.")
                    entries[info.filename] = info
                if "theme.json" not in entries:
                    raise ThemeError("This is not a Titans theme.")
                with archive.open(entries["theme.json"]) as file:
                    text = file.read(MAX_SETTINGS_BYTES + 1)
        except (OSError, zipfile.BadZipFile, NotImplementedError, EOFError, ValueError) as error:
            raise ThemeError("This is not a Titans theme, or the file is damaged.") from error
        if len(text) > MAX_SETTINGS_BYTES:
            raise ThemeError("This is not a Titans theme.")
        try:
            data = json.loads(text)
        except (ValueError, RecursionError) as error:
            raise ThemeError("The theme file is damaged.") from error
        self.settings = _check(data)
        self.accent = data["colors"]["accent"]
        self.name = clean_name(data.get("name", "")) or clean_name(self.path.stem) or "Imported theme"
        self.media = {}  # Kind -> name in the archive.
        for kind, (_setting, limit, kinds) in MEDIA.items():
            names = [kind + extension for extension in kinds if kind + extension in entries]
            if len(names) > 1:
                raise ThemeError("The theme file is damaged.")
            if names:
                if entries[names[0]].file_size > limit:
                    raise ThemeError(f"The {MEDIA_LABELS[kind]} of this theme is too large.")
                self.media[kind] = names[0]

    def _unpack(self, folder):
        """Put the media into a folder; returns their settings."""
        settings = {}
        with zipfile.ZipFile(self.path) as archive:
            for kind, name in self.media.items():
                setting, limit, kinds = MEDIA[kind]
                target, size = folder / name, 0
                with archive.open(name) as source, target.open("wb") as file:
                    while chunk := source.read(1024 * 1024):
                        if not size and not _is_kind(target.suffix, chunk[:16], kinds):
                            raise ThemeError(f"The {MEDIA_LABELS[kind]} of this theme is not what its name says.")
                        size += len(chunk)
                        if size > limit:
                            raise ThemeError(f"The {MEDIA_LABELS[kind]} of this theme is too large.")
                        file.write(chunk)
                if not size:
                    raise ThemeError("The theme file is damaged.")
                settings[setting] = name
        return settings

    def install(self, config):
        """Store the media and return the settings that change; the config itself is not touched."""
        settings = dict(self.settings)
        if self.media:
            themes = themes_folder()
            folder = None
            try:
                themes.mkdir(parents=True, exist_ok=True)
                slug = re.sub(r"[^a-z0-9]+", "-", self.name.lower()).strip("-") or "theme"
                folder = Path(tempfile.mkdtemp(prefix=slug + "-", dir=themes))
                settings.update({setting: str(folder / name) for setting, name in self._unpack(folder).items()})
            except (OSError, zipfile.BadZipFile, NotImplementedError, EOFError, ValueError, ThemeError) as error:
                if folder is not None:
                    shutil.rmtree(folder, ignore_errors=True)
                if isinstance(error, ThemeError):
                    raise
                raise ThemeError(f"The theme could not be unpacked: {error}") from error
            if "sound" in self.media:
                settings["_nav_sound_choice"] = CUSTOM_CHOICE
        accents = dict(config.get("_custom_colors") or {})
        name, number = self.name, 2
        while name in accents and accents[name].lower() != self.accent.lower():
            name, number = f"{self.name} {number}", number + 1
        settings["_theme"] = name
        settings["_custom_colors"] = {**accents, name: accents.get(name, self.accent)}
        settings[BEFORE_IMPORT] = {key: config[key] for key in SETTINGS if key in config}
        return settings


def remove_unused(config):
    """Delete the media of imported themes that neither the current nor the previous look uses."""
    previous = config.get(BEFORE_IMPORT) or {}
    used = {
        Path(str(look.get(setting) or "")).parent
        for look in (config, previous) for setting, _limit, _kinds in MEDIA.values()
    }
    themes = themes_folder()
    for folder in themes.iterdir() if themes.is_dir() else ():
        if folder.is_dir() and not folder.is_symlink() and folder not in used:
            shutil.rmtree(folder, ignore_errors=True)
