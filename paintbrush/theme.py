"""Light and dark appearance.

Paintbrush draws with GTK's built-in Adwaita theme (its light or dark variant)
plus its own ribbon colours, so the ribbon looks right on every desktop.

In "auto" mode it follows the desktop. It checks three things, and if any of
them says dark, the app goes dark:
  * the freedesktop portal's color-scheme (what Cinnamon, GNOME and KDE set),
  * GNOME's org.gnome.desktop.interface color-scheme key,
  * how bright the desktop's own GTK theme really is.
All of them are watched, so switching the desktop's style switches the app.

Code that draws with cairo asks for colours with `color(name)`. Code that needs
to redraw when the theme changes connects to `Theme`'s "changed" signal.
"""

import os

from gi.repository import Gdk, Gio, GLib, GObject, Gtk

MODES = ("auto", "light", "dark")

_PORTAL_BUS = "org.freedesktop.portal.Desktop"
_PORTAL_PATH = "/org/freedesktop/portal/desktop"
_PORTAL_IFACE = "org.freedesktop.portal.Settings"
_APPEARANCE = "org.freedesktop.appearance"

# Colour tokens. The CSS below uses them as @pb_<name>; cairo code reads them
# with color(name). Values are #rrggbb or #rrggbbaa.
LIGHT = {
    "tabs_bg": "#ffffff",
    "ribbon_bg": "#f5f6f7",
    "border": "#dadbdc",
    "fg": "#262626",
    "tab_fg": "#3b3b3b",
    "dim_fg": "#6d6d6d",
    "hover_bg": "#e5f1fb",
    "hover_border": "#cce4f7",
    "checked_bg": "#cce4f7",
    "checked_border": "#99c9ef",
    "gallery_bg": "#ffffff",
    "swatch_border": "#a0a0a0",
    "swatch_hover": "#3c7fb1",
    "status_bg": "#f0f0f0",
    "status_fg": "#3b3b3b",
    "file_bg": "#1979ca",
    "file_hover": "#2a8ad4",
    # drawn with cairo
    "workspace": "#ccd6e6",
    "shadow": "#33405a2e",
    "ruler_bg": "#f7f9fc",
    "ruler_line": "#9ea8b8",
    "ruler_text": "#596170",
    "swatch_empty": "#ffffff",
}

DARK = {
    "tabs_bg": "#1f1f1f",
    "ribbon_bg": "#2b2b2b",
    "border": "#3c3c3c",
    "fg": "#e8e8e8",
    "tab_fg": "#c8c8c8",
    "dim_fg": "#9a9a9a",
    "hover_bg": "#35414e",
    "hover_border": "#4a5c70",
    "checked_bg": "#2b4865",
    "checked_border": "#3f6f9e",
    "gallery_bg": "#222222",
    "swatch_border": "#707070",
    "swatch_hover": "#62a8e5",
    "status_bg": "#242424",
    "status_fg": "#c8c8c8",
    "file_bg": "#1a6db3",
    "file_hover": "#2a82cc",
    "workspace": "#1b1e23",
    "shadow": "#00000080",
    "ruler_bg": "#262626",
    "ruler_line": "#4b5058",
    "ruler_text": "#a8afba",
    "swatch_empty": "#3a3a3a",
}

# Colours are set on widgets such as buttons and tabs, never on the labels
# inside them. GTK hangs a drop-down menu's style node under the button that
# opens it, so a "button label" rule would also colour that menu's items.
# The menu's own window resets the inherited colour, so plain inheritance is safe.
RULES = """
.ribbon { background-color: @pb_ribbon_bg; border-bottom: 1px solid @pb_border; }
.ribbon notebook header { background-color: @pb_tabs_bg; border-bottom: 1px solid @pb_border; }
.ribbon notebook header tab { padding: 2px 14px; min-height: 18px; border: none;
    color: @pb_tab_fg; }
.ribbon notebook header tab:checked { background-color: @pb_ribbon_bg; color: @pb_fg;
    border: 1px solid @pb_border; border-bottom-color: @pb_ribbon_bg; }
.ribbon notebook stack { background-color: @pb_ribbon_bg; }
.ribbon .file-button { background-image: none; background-color: @pb_file_bg; color: #ffffff;
    border-radius: 0; border: none; padding: 2px 16px; box-shadow: none; text-shadow: none; }
.ribbon .file-button:hover, .ribbon .file-button:checked { background-color: @pb_file_hover; }
.ribbon .group-label { color: @pb_dim_fg; font-size: 85%; }
.ribbon button { background-image: none; background-color: transparent; color: @pb_fg;
    border: 1px solid transparent; border-radius: 0; box-shadow: none; padding: 1px 3px;
    min-height: 0; min-width: 0; text-shadow: none; -gtk-icon-shadow: none; }
.ribbon button:hover { background-color: @pb_hover_bg; border-color: @pb_hover_border; }
.ribbon button:checked, .ribbon button:active { background-color: @pb_checked_bg;
    border-color: @pb_checked_border; }
.ribbon button:disabled { color: @pb_dim_fg; }
.ribbon .gallery { background-color: @pb_gallery_bg; border: 1px solid @pb_border; }
.ribbon .gallery button { padding: 1px; }
.ribbon .swatch { padding: 1px; border: 1px solid @pb_swatch_border; }
.ribbon .swatch:hover { border-color: @pb_swatch_hover; }
.ribbon checkbutton { color: @pb_fg; }
.ribbon entry, .ribbon combobox button { min-height: 22px; padding-top: 0; padding-bottom: 0; }
popover.ribbon-popup { background-color: @pb_ribbon_bg; }
popover.ribbon-popup > .ribbon { background-color: transparent; border: none; }
.statusbar { background-color: @pb_status_bg; border-top: 1px solid @pb_border;
    color: @pb_status_fg; }
"""


def css(dark):
    tokens = DARK if dark else LIGHT
    defs = "".join("@define-color pb_%s %s;\n" % (k, _css_color(v)) for k, v in tokens.items())
    return (defs + RULES).encode()


def _css_color(value):
    r, g, b, a = parse(value)
    if a >= 1:
        return value[:7]
    return "rgba(%d,%d,%d,%.3f)" % (round(r * 255), round(g * 255), round(b * 255), a)


def parse(value):
    h = value.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
    return r, g, b, a


_dark = False


def is_dark():
    return _dark


def color(name):
    """(r, g, b, a) floats of a colour token for the current appearance."""
    return parse((DARK if _dark else LIGHT)[name])


def prefers_dark(portal_scheme, gnome_scheme, theme_is_dark):
    """Any sign of dark wins: the portal's color-scheme (1 means dark), GNOME's
    color-scheme key, or a dark desktop GTK theme (theme_is_dark is a callable,
    so the theme is only measured when the other two don't settle it)."""
    return portal_scheme == 1 or gnome_scheme == "prefer-dark" or bool(theme_is_dark())


def _luminance(rgba):
    def lin(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(rgba.red) + 0.7152 * lin(rgba.green) + 0.0722 * lin(rgba.blue)


def _settings(schema_id, key):
    """Gio.Settings for schema_id if it is installed and has key, else None."""
    source = Gio.SettingsSchemaSource.get_default()
    schema = source.lookup(schema_id, True) if source else None
    if schema is None or not schema.has_key(key):
        return None
    return Gio.Settings.new_full(schema, None, None)


class Theme(GObject.Object):
    """Owns the app-wide appearance. Create it once, after Gtk is initialised."""

    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, mode="auto"):
        super().__init__()
        self.mode = mode if mode in MODES else "auto"
        self.dark = False
        self._applied = False
        self._theme_cache = {}

        # The desktop's GTK theme, read before we replace it with Adwaita.
        # GTK_THEME would override whatever we ask GTK for, so remember it as
        # the desktop's choice and take it out of the environment.
        gs = Gtk.Settings.get_default()
        env = os.environ.pop("GTK_THEME", "")
        if env:
            name, _, variant = env.partition(":")
            self._desktop_theme = (name, variant or None)
            self._follow_theme_key = False
        else:
            self._desktop_theme = (gs.props.gtk_theme_name or "Adwaita",
                                   "dark" if gs.props.gtk_application_prefer_dark_theme else None)
            self._follow_theme_key = True

        self._watch_desktop()
        self._provider = Gtk.CssProvider()
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(screen, self._provider,
                                                     Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.apply()

    # --- public -------------------------------------------------------------------
    def set_mode(self, mode):
        if mode in MODES and mode != self.mode:
            self.mode = mode
            self.apply()

    def desktop_prefers_dark(self):
        gnome = self._gnome.get_string("color-scheme") if self._gnome is not None else None
        return prefers_dark(self._portal_scheme, gnome,
                            lambda: self._theme_is_dark(*self._desktop_theme))

    def apply(self):
        global _dark
        dark = self.mode == "dark" or (self.mode == "auto" and self.desktop_prefers_dark())
        changed = dark != self.dark or not self._applied
        self.dark = _dark = dark
        gs = Gtk.Settings.get_default()
        if gs is not None:
            if gs.props.gtk_theme_name != "Adwaita":
                gs.props.gtk_theme_name = "Adwaita"
            if gs.props.gtk_application_prefer_dark_theme != dark:
                gs.props.gtk_application_prefer_dark_theme = dark
        if changed:
            self._provider.load_from_data(css(dark))
            self._applied = True
            self.emit("changed")

    # --- desktop signals ------------------------------------------------------------
    def _watch_desktop(self):
        self._portal_scheme = None
        self._bus = None
        try:
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            pass
        if self._bus is not None:
            self._portal_scheme = self._read_portal()
            self._bus.signal_subscribe(_PORTAL_BUS, _PORTAL_IFACE, "SettingChanged", _PORTAL_PATH,
                                       None, Gio.DBusSignalFlags.NONE, self._on_portal_signal)

        self._gnome = _settings("org.gnome.desktop.interface", "color-scheme")
        if self._gnome is not None:
            self._gnome.connect("changed::color-scheme", lambda *_: self._desktop_changed())

        self._theme_key = None
        if self._follow_theme_key:
            desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
            schema = ("org.cinnamon.desktop.interface" if "cinnamon" in desktop else
                      "org.mate.interface" if "mate" in desktop else "org.gnome.desktop.interface")
            self._theme_key = _settings(schema, "gtk-theme")
            if self._theme_key is not None:
                self._theme_key.connect("changed::gtk-theme", self._on_theme_key)

    def _read_portal(self):
        """The portal's color-scheme: 0 no preference, 1 dark, 2 light, None unknown.
        It is not started on demand, so a desktop without one costs nothing."""
        args = GLib.Variant("(ss)", (_APPEARANCE, "color-scheme"))
        for method in ("ReadOne", "Read"):
            try:
                reply = self._bus.call_sync(_PORTAL_BUS, _PORTAL_PATH, _PORTAL_IFACE, method, args,
                                            GLib.VariantType.new("(v)"),
                                            Gio.DBusCallFlags.NO_AUTO_START, 500, None)
            except GLib.Error:
                continue
            value = reply.unpack()[0]  # unpack() also unwraps Read's extra variant
            if isinstance(value, int):
                return value
        return None

    def _on_portal_signal(self, _bus, _sender, _path, _iface, _signal, params):
        namespace, key, value = params.unpack()
        if namespace == _APPEARANCE and key == "color-scheme" and isinstance(value, int):
            self._portal_scheme = value
            self._desktop_changed()

    def _on_theme_key(self, settings, _key):
        self._desktop_theme = (settings.get_string("gtk-theme") or "Adwaita", None)
        self._desktop_changed()

    def _desktop_changed(self):
        if self.mode == "auto":
            self.apply()

    # --- theme brightness -------------------------------------------------------------
    def _theme_is_dark(self, name, variant):
        key = (name, variant)
        if key not in self._theme_cache:
            self._theme_cache[key] = self._measure_theme(name, variant)
        return self._theme_cache[key]

    @staticmethod
    def _measure_theme(name, variant):
        """Load the theme on the side and look at its window background colour.
        Names lie ('Mint-Y-Darker' is a light theme), colours don't."""
        guess = variant == "dark" or "dark" in name.lower()
        if not _theme_installed(name):
            return guess  # GTK would quietly measure Adwaita instead
        try:
            provider = Gtk.CssProvider.get_named(name, variant)
            ctx = Gtk.StyleContext()
            path = Gtk.WidgetPath()
            path.append_type(Gtk.Window)
            ctx.set_path(path)
            ctx.add_provider(provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 100)
            found, bg = ctx.lookup_color("theme_bg_color")
            if found:
                return _luminance(bg) < 0.2
        except Exception:
            pass
        return guess


def _theme_installed(name):
    """True if GTK 3 can find the theme: built in, or in one of the theme folders."""
    try:
        Gio.resources_get_info("/org/gtk/libgtk/theme/%s/gtk.css" % name,
                               Gio.ResourceLookupFlags.NONE)
        return True
    except GLib.Error:
        pass
    roots = [os.path.join(GLib.get_user_data_dir(), "themes"),
             os.path.join(GLib.get_home_dir(), ".themes")]
    roots += [os.path.join(d, "themes") for d in GLib.get_system_data_dirs()]
    for root in roots:
        folder = os.path.join(root, name)
        try:
            subdirs = os.listdir(folder)
        except OSError:
            continue
        if any(d.startswith("gtk-3.") and os.path.isfile(os.path.join(folder, d, "gtk.css"))
               for d in subdirs):
            return True
    return False
