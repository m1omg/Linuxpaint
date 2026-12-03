"""Persistent user settings.

Classic Paint keeps its state under HKCU\\...\\Applets\\Paint (View and Text
keys).  We keep the same set of knobs in a small JSON file under
$XDG_CONFIG_HOME/paintbrush/settings.json.
"""

import json
import os

from gi.repository import GLib

DEFAULTS = {
    # View
    "show_status_bar": True,
    "show_grid": False,
    "show_rulers": False,
    "show_thumbnail": False,
    "unit_setting": "pixels",  # pixels | inches | centimeters
    "bmp_width": 1152,  # size of a new picture
    "bmp_height": 648,
    "window_width": 1180,
    "window_height": 820,
    "window_maximized": False,
    # Text tool
    "text_typeface": "Liberation Sans",
    "text_point_size": 11,
    "text_bold": False,
    "text_italic": False,
    "text_underline": False,
    "text_strikeout": False,
    "text_opaque": False,
    # Misc
    "custom_colors": [],  # list of [r, g, b]
    "recent_files": [],
    "appearance": "auto",  # auto (follow the desktop) | light | dark
}

MAX_RECENT = 9


def _config_path():
    return os.path.join(GLib.get_user_config_dir(), "paintbrush", "settings.json")


class Settings:
    def __init__(self, path=None):
        self.path = path or _config_path()
        self.values = dict(DEFAULTS)
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            for key, default in DEFAULTS.items():
                if key in data and isinstance(data[key], type(default)):
                    self.values[key] = data[key]

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.values, f, indent=2)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def __getitem__(self, key):
        return self.values[key]

    def __setitem__(self, key, value):
        self.values[key] = value

    def add_recent(self, path):
        path = os.path.abspath(path)
        recent = [p for p in self.values["recent_files"] if p != path]
        recent.insert(0, path)
        self.values["recent_files"] = recent[:MAX_RECENT]
