"""Ribbon-style command bar: a File menu plus Home, View and (while typing)
Text tabs.  Buttons are bound to the window's Gio actions."""

import math

import cairo
from gi.repository import Gdk, GLib, Gtk, PangoCairo

from . import shapes, theme
from .editor import BRUSHES, PALETTE, CUSTOM_SLOTS
from .imageops import rgb_float
from .layout import SimpleContainer, place

try:
    from . import icons as _icons
except Exception:  # pragma: no cover - keeps the app usable without artwork
    _icons = None


class InkImage(Gtk.DrawingArea):
    """A small drawing in the widget's current text colour. Like a label, it
    follows the light or dark theme and the hover, checked and disabled states.

    paint(cr, rgba, width, height, scale) does the drawing."""

    def __init__(self, w, h, paint):
        super().__init__()
        self._paint = paint
        self.set_size_request(w, h)

    def do_draw(self, cr):
        ctx = self.get_style_context()
        c = ctx.get_color(ctx.get_state())
        alloc = self.get_allocation()
        self._paint(cr, (c.red, c.green, c.blue, c.alpha), alloc.width, alloc.height,
                    self.get_scale_factor())
        return False


def _ink_icon(name, size):
    def paint(cr, rgba, w, h, scale):
        cr.set_source_rgba(*rgba)
        cr.mask_surface(_icons.icon_surface(name, size, scale), (w - size) // 2, (h - size) // 2)
    return InkImage(size, size, paint)


def icon(name, size):
    if _icons is not None:
        try:
            if name in _icons.SYMBOLIC:
                return _ink_icon(name, size)
            return _icons.icon_image(name, size)
        except Exception:
            pass
    img = Gtk.Image()
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr = cairo.Context(surf)
    cr.set_source_rgb(0.7, 0.72, 0.76)
    cr.rectangle(2, 2, size - 4, size - 4)
    cr.fill()
    img.set_from_surface(surf)
    return img


# --- building blocks ---------------------------------------------------------------

def _group_label(title):
    label = Gtk.Label(label=title)
    label.get_style_context().add_class("group-label")
    return label


class RibbonGroup:
    """A titled group of controls on a ribbon tab.

    When the tab has room, the controls sit in the ribbon with the title
    underneath. When it does not, the group shows as a single button with
    the group's icon and title, and the same controls drop down below it.
    Groups with a lower `rank` collapse first; a group whose `rank` is None,
    one that is already a single drop-down button, never collapses.
    `image` replaces the icon on the collapsed button."""

    def __init__(self, title, content, icon_name, rank, image=None):
        self.title = title
        self.content = content
        self.rank = rank
        self._full_size = (0, 0, 0, 0)  # min/natural width, min/natural height

        self.full = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        self.full.set_margin_start(4)
        self.full.set_margin_end(4)
        self.full.set_margin_top(3)
        self.full.pack_start(content, True, True, 0)
        self.full.pack_end(_group_label(title), False, False, 1)

        self.button = Gtk.ToggleButton()
        self.button.add(_big_content(icon_name, title, arrow=True, image=image))
        self.button.set_tooltip_text(title)
        self.button.set_margin_start(2)
        self.button.set_margin_end(2)
        self.button.set_margin_top(3)
        self.button.set_margin_bottom(1)  # a two-line title still fits the ribbon's height
        self.button.connect("toggled", self._on_toggled)

        self.sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        self.sep.set_margin_top(4)
        self.sep.set_margin_bottom(4)

        self.popover = None
        self._popup_box = None

    def widgets(self):
        return self.full, self.button, self.sep

    def is_open(self):
        """True while the controls are away in the drop-down."""
        return self.content.get_parent() is not self.full

    def full_size(self):
        """Size of the expanded group, remembered while its controls are away."""
        if not self.is_open():
            widths = self.full.get_preferred_width()
            self._full_size = widths + self.full.get_preferred_height_for_width(widths[1])
        return self._full_size

    def button_size(self):
        """Natural width of the collapsed button, and its height at that width
        (measured without a width, a title like "Show or hide" would wrap)."""
        width = self.button.get_preferred_width()[1]
        return (width,) + self.button.get_preferred_height_for_width(width)

    def close(self):
        if self.popover is not None and self.popover.get_visible():
            self.popover.popdown()

    def _on_toggled(self, button):
        if not button.get_active():
            self.close()
            return
        if self.popover is None:
            self._make_popover()
        self._move_content(self._popup_box)
        self.popover.popup()

    def _make_popover(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        box.get_style_context().add_class("ribbon")  # same look as in the ribbon
        box.pack_end(_group_label(self.title), False, False, 1)
        box.show_all()
        pop = Gtk.Popover.new(self.button)
        pop.set_position(Gtk.PositionType.BOTTOM)
        pop.get_style_context().add_class("ribbon-popup")
        pop.add(box)
        pop.connect("closed", lambda *_: self.button.set_active(False))
        # Bring the controls home only once the closing animation has finished.
        pop.connect("unmap", lambda *_: self.button.get_active() or self._move_content(self.full))
        self.popover, self._popup_box = pop, box

    def _move_content(self, box):
        parent = self.content.get_parent()
        if parent is box:
            return
        if parent is not None:
            parent.remove(self.content)
        box.pack_start(self.content, True, True, 0)


class RibbonPage(SimpleContainer):
    """One ribbon tab: groups side by side. When the window is too narrow
    for all of them, the lowest-ranked groups collapse into drop-down
    buttons, so the ribbon never holds the window open."""

    __gtype_name__ = "PaintbrushRibbonPage"

    def __init__(self):
        super().__init__()
        self.groups = []

    def add_group(self, title, content, icon_name, rank, image=None):
        grp = RibbonGroup(title, content, icon_name, rank, image)
        self.groups.append(grp)
        for widget in grp.widgets():
            self.add_child(widget)
        return grp

    def close_popups(self):
        for grp in self.groups:
            grp.close()

    # --- size ---------------------------------------------------------------------
    def _measure(self):
        """(group, expanded width, collapsed width, separator width) per group."""
        sizes = []
        for grp in self.groups:
            full = grp.full_size()[1]
            compact = grp.button_size()[0]
            sep = grp.sep.get_preferred_width()[1]
            sizes.append((grp, full, compact, sep))
        return sizes

    def do_get_preferred_width(self):
        minimum = natural = 0
        for grp, full, compact, sep in self._measure():
            minimum += (full if grp.rank is None else min(full, compact)) + sep
            natural += full + sep
        return minimum, natural

    def do_get_preferred_height(self):
        minimum = natural = 0
        for grp in self.groups:
            _mw, _nw, full_min, full_nat = grp.full_size()
            _bw, btn_min, btn_nat = grp.button_size()
            sep_min, sep_nat = grp.sep.get_preferred_height()
            minimum = max(minimum, full_min, btn_min, sep_min)
            natural = max(natural, full_nat, btn_nat, sep_nat)
        return minimum, natural

    @staticmethod
    def choose_collapsed(sizes, width):
        """The groups to collapse so the rest fit in `width` pixels.

        sizes: (group, expanded width, collapsed width, separator width).
        Groups collapse in rank order; then, most important first, any
        group that fits again after a wider one collapsed is reopened. A
        group whose drop-down is open stays collapsed."""
        need = sum(full + sep for _g, full, _c, sep in sizes)
        collapsed = set()
        for grp, full, compact, _sep in sizes:
            if grp.is_open():
                collapsed.add(grp)
                need -= full - compact
        savers = sorted((s for s in sizes
                         if s[0].rank is not None and s[2] < s[1] and s[0] not in collapsed),
                        key=lambda s: s[0].rank)
        for grp, full, compact, _sep in savers:
            if need <= width:
                break
            collapsed.add(grp)
            need -= full - compact
        for grp, full, compact, _sep in reversed(savers):
            if grp in collapsed and need + full - compact <= width:
                collapsed.discard(grp)
                need += full - compact
        return collapsed

    def do_size_allocate(self, allocation):
        self.set_allocation(allocation)
        sizes = self._measure()
        collapsed = self.choose_collapsed(sizes, allocation.width)
        x = allocation.x
        for grp, full, compact, sep in sizes:
            if grp in collapsed:
                shown, hidden, width = grp.button, grp.full, compact
            else:
                shown, hidden, width = grp.full, grp.button, full
            place(shown, x, allocation.y, width, allocation.height)
            shown.set_child_visible(True)
            hidden.set_child_visible(False)
            x += width
            place(grp.sep, x, allocation.y, sep, allocation.height)
            x += sep


def _big_content(icon_name, label, arrow=False, image=None):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
    box.pack_start(image or icon(icon_name, 32), False, False, 0)
    text = Gtk.Label(label=label)
    text.set_justify(Gtk.Justification.CENTER)
    text.set_line_wrap(True)
    text.set_max_width_chars(8)
    box.pack_start(text, False, False, 0)
    if arrow:
        box.pack_start(icon("dropdown", 16) if _icons else Gtk.Label(label="▾"), False, False, 0)
    return box


def big_button(icon_name, label, action=None, tooltip=None, toggle=False, target=None):
    btn = Gtk.ToggleButton() if toggle else Gtk.Button()
    btn.add(_big_content(icon_name, label))
    if action:
        btn.set_action_name(action)
        if target is not None:
            btn.set_action_target_value(target)
    btn.set_tooltip_text(tooltip or label)
    btn.set_valign(Gtk.Align.START)
    return btn


def big_menu_button(icon_name, label, menu, tooltip=None, image=None):
    btn = Gtk.MenuButton()
    btn.set_use_popover(False)
    btn.add(_big_content(icon_name, label, True, image))
    btn.set_popup(menu)
    btn.set_tooltip_text(tooltip or label)
    btn.set_valign(Gtk.Align.START)
    return btn


def small_button(icon_name, label, action=None, tooltip=None, toggle=False, target=None):
    btn = Gtk.ToggleButton() if toggle else Gtk.Button()
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    if icon_name:
        box.pack_start(icon(icon_name, 16), False, False, 0)
    if label:
        box.pack_start(Gtk.Label(label=label, xalign=0), False, False, 0)
    btn.add(box)
    if action:
        btn.set_action_name(action)
        if target is not None:
            btn.set_action_target_value(target)
    btn.set_tooltip_text(tooltip or label)
    btn.set_halign(Gtk.Align.START)
    return btn


def small_menu_button(icon_name, label, menu, tooltip=None):
    btn = Gtk.MenuButton()
    btn.set_use_popover(False)
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    if icon_name:
        box.pack_start(icon(icon_name, 16), False, False, 0)
    box.pack_start(Gtk.Label(label=label, xalign=0), False, False, 0)
    box.pack_start(icon("dropdown", 16) if _icons else Gtk.Label(label="▾"), False, False, 0)
    btn.add(box)
    btn.set_popup(menu)
    btn.set_tooltip_text(tooltip or label)
    btn.set_halign(Gtk.Align.START)
    return btn


def menu_item(label, action=None, icon_name=None, target=None, accel=None, image=None):
    item = Gtk.MenuItem()
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    if image is not None:
        box.pack_start(image, False, False, 0)
    elif icon_name:
        box.pack_start(icon(icon_name, 16), False, False, 0)
    else:
        spacer = Gtk.Box()
        spacer.set_size_request(16, 16)
        box.pack_start(spacer, False, False, 0)
    box.pack_start(Gtk.Label(label=label, xalign=0), True, True, 0)
    if accel:
        acc = Gtk.Label(label=accel, xalign=1)
        acc.get_style_context().add_class("dim-label")
        box.pack_end(acc, False, False, 0)
    item.add(box)
    if action:
        item.set_action_name(action)
        if target is not None:
            item.set_action_target_value(target)
    return item


def build_menu(entries):
    """entries: list of menu_item()s, None for separators, or Gtk.MenuItem."""
    menu = Gtk.Menu()
    for entry in entries:
        menu.append(Gtk.SeparatorMenuItem() if entry is None else entry)
    menu.show_all()
    return menu


def check_item(label, getter, setter):
    item = Gtk.CheckMenuItem(label=label)
    guard = {"busy": False}

    def on_toggled(widget):
        if not guard["busy"]:
            setter(widget.get_active())

    item.connect("toggled", on_toggled)

    def sync():
        guard["busy"] = True
        item.set_active(getter())
        guard["busy"] = False

    item.sync = sync
    return item


def S(value):
    return GLib.Variant("s", value)


def I(value):
    return GLib.Variant("i", value)


# --- colour widgets ---------------------------------------------------------------------

def draw_swatch(cr, rgb, w, h, empty=False):
    if empty:
        cr.set_source_rgba(*theme.color("swatch_empty"))
        cr.rectangle(0, 0, w, h)
        cr.fill()
        return
    cr.set_source_rgb(*rgb_float(rgb))
    cr.rectangle(0, 0, w, h)
    cr.fill()


class Swatch(Gtk.DrawingArea):
    def __init__(self, w, h, getter):
        super().__init__()
        self.getter = getter
        self.set_size_request(w, h)

    def do_draw(self, cr):
        alloc = self.get_allocation()
        rgb = self.getter()
        draw_swatch(cr, rgb or (255, 255, 255), alloc.width, alloc.height, rgb is None)


class ColorIndicator(Gtk.DrawingArea):
    """Color 1 over Color 2, for the button of a collapsed Colors group."""

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.set_size_request(32, 32)
        editor.connect("colors-changed", lambda *_: self.queue_draw())

    def do_draw(self, cr):
        alloc = self.get_allocation()
        x0, y0 = (alloc.width - 32) // 2, (alloc.height - 32) // 2
        border = theme.color("swatch_border")
        for rgb, x, y in ((self.editor.color2, 12, 12), (self.editor.color1, 2, 2)):
            cr.rectangle(x0 + x + 0.5, y0 + y + 0.5, 17, 17)
            cr.set_source_rgb(*rgb_float(rgb))
            cr.fill_preserve()
            cr.set_source_rgba(*border)
            cr.set_line_width(1)
            cr.stroke()
        return False


class ColorsGroup(Gtk.Box):
    """Color 1 / Color 2 selectors, the palette and Edit colors."""

    def __init__(self, window, editor):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        self.window = window
        self.editor = editor
        self.swatches = []
        for which, label in ((1, "Color\n1"), (2, "Color\n2")):
            btn = Gtk.ToggleButton()
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            sw = Swatch(26 if which == 1 else 22, 26 if which == 1 else 22,
                        (lambda w=which: editor.color1 if w == 1 else editor.color2))
            sw.set_halign(Gtk.Align.CENTER)
            frame = Gtk.Frame()
            frame.add(sw)
            frame.set_halign(Gtk.Align.CENTER)
            box.pack_start(frame, False, False, 2)
            text = Gtk.Label(label=label)
            text.set_justify(Gtk.Justification.CENTER)
            box.pack_start(text, False, False, 0)
            btn.add(box)
            btn.set_action_name("win.active-color")
            btn.set_action_target_value(I(which))
            btn.set_tooltip_text("Color %d (%s)" % (which, "foreground" if which == 1 else "background"))
            btn.set_valign(Gtk.Align.START)
            btn.set_size_request(44, -1)
            self.swatches.append(sw)
            self.pack_start(btn, False, False, 0)
        grid = Gtk.Grid(row_spacing=2, column_spacing=2)
        grid.set_valign(Gtk.Align.START)
        grid.set_margin_top(2)
        self.palette_cells = []
        for i in range(30):
            cell = Gtk.Button()
            cell.get_style_context().add_class("swatch")
            idx = i
            sw = Swatch(14, 14, lambda idx=idx: self._palette_color(idx))
            cell.add(sw)
            cell.connect("button-press-event", self._on_palette_press, idx)
            grid.attach(cell, i % 10, i // 10, 1, 1)
            self.palette_cells.append(sw)
        self.pack_start(grid, False, False, 4)
        edit = big_button("edit_colors", "Edit\ncolors", "win.edit-colors")
        self.pack_start(edit, False, False, 0)
        editor.connect("colors-changed", lambda *_: self.refresh())

    def _palette_color(self, idx):
        if idx < 20:
            return PALETTE[idx]
        custom = self.editor.custom_colors
        j = idx - 20
        return custom[j] if j < len(custom) else None

    def _on_palette_press(self, _widget, event, idx):
        rgb = self._palette_color(idx)
        if rgb is None:
            if event.button == 1:
                self.window.activate_action("edit-colors", None)
            return True
        if event.button == 3:
            self.editor.set_color(2, rgb)
        else:
            self.editor.set_color(self.window.active_color, rgb)
        return True

    def refresh(self):
        for sw in self.swatches + self.palette_cells:
            sw.queue_draw()


# --- the ribbon -------------------------------------------------------------------------------

class Ribbon(Gtk.Box):
    def __init__(self, window, editor):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.editor = editor
        self.get_style_context().add_class("ribbon")
        self.notebook = Gtk.Notebook()
        self.notebook.set_show_border(False)
        self.pack_start(self.notebook, False, False, 0)

        file_btn = Gtk.MenuButton(label="File")
        file_btn.set_use_popover(False)
        file_btn.get_style_context().add_class("file-button")
        self.file_menu = self._file_menu()
        file_btn.set_popup(self.file_menu)
        file_btn.set_tooltip_text("File")
        file_btn.show_all()
        self.notebook.set_action_widget(file_btn, Gtk.PackType.START)

        self.pages = [self._home_page(), self._view_page(), self._text_page()]
        self.home, self.view_page, self.text_page = (self._scroller(p) for p in self.pages)
        self.notebook.append_page(self.home, Gtk.Label(label="Home"))
        self.notebook.append_page(self.view_page, Gtk.Label(label="View"))
        self.notebook.append_page(self.text_page, Gtk.Label(label="Text"))
        self.show_all()
        self.text_page.hide()
        editor.connect("text-editing-changed", self._on_text_editing)
        editor.connect("tool-changed", lambda *_: self._sync_tool_widgets())
        editor.connect("options-changed", lambda *_: self._sync_tool_widgets())
        self._sync_tool_widgets()
        self._close_popups_after_commands()

    # --- narrow windows ----------------------------------------------------------
    def _scroller(self, page):
        """Wrap a tab so that, if even its collapsed groups don't fit, it
        scrolls sideways instead of making the window wider."""
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        sw.set_propagate_natural_width(True)
        sw.set_propagate_natural_height(True)
        sw.add(page)
        sw.get_child().set_shadow_type(Gtk.ShadowType.NONE)
        sw.connect("scroll-event", self._on_page_scroll)
        return sw

    @staticmethod
    def _on_page_scroll(sw, event):
        """Let an ordinary mouse wheel slide a tab that is cut off."""
        adj = sw.get_hadjustment()
        room = adj.get_upper() - adj.get_page_size()
        if room <= 0:
            return False
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            _ok, _dx, delta = event.get_scroll_deltas()
        elif event.direction == Gdk.ScrollDirection.UP:
            delta = -1
        elif event.direction == Gdk.ScrollDirection.DOWN:
            delta = 1
        else:
            delta = 0
        if not delta:
            return False  # sideways scrolling: GTK already handles it
        step = adj.get_page_size() ** (2 / 3)  # the step GTK uses for a wheel click
        adj.set_value(max(adj.get_lower(), min(room, adj.get_value() + delta * step)))
        return True

    def close_popups(self):
        for page in self.pages:
            page.close_popups()

    def _close_popups_after_commands(self):
        """Close a collapsed group's drop-down once a command in it has run,
        as the ribbon does when a button in it is clicked.

        Stateless actions are watched through "activate" and stateful ones
        through "change-state": a GSimpleAction stops forwarding activation
        to change-state as soon as any "activate" handler is connected."""
        def watch(action):
            signal = "activate" if action.get_state() is None else "change-state"
            return action.connect(signal, lambda *_: self.close_popups())

        for name in self.window.list_actions():
            watch(self.window.lookup_action(name))
        app = self.window.get_application()
        appearance = app.lookup_action("appearance") if app else None
        if appearance is not None:
            handler = watch(appearance)
            self.connect("destroy", lambda *_: appearance.disconnect(handler))
        # Palette swatches set colours directly rather than through an action.
        self.editor.connect("colors-changed", lambda *_: self.close_popups())

    # --- file menu -----------------------------------------------------------------
    def _file_menu(self):
        save_as = build_menu([
            menu_item("PNG picture", "win.save-as", "save_as", S("png")),
            menu_item("JPEG picture", "win.save-as", "save_as", S("jpeg")),
            menu_item("BMP picture", "win.save-as", "save_as", S("bmp24")),
            menu_item("GIF picture", "win.save-as", "save_as", S("gif")),
            None,
            menu_item("Other formats…", "win.save-as", "save_as", S(""), "F12"),
        ])
        print_menu = build_menu([
            menu_item("Print…", "win.print", "print", accel="Ctrl+P"),
            menu_item("Page setup…", "win.page-setup", "page_setup"),
            menu_item("Print preview", "win.print-preview", "print_preview"),
        ])
        wallpaper = build_menu([
            menu_item("Fill", "win.wallpaper", "wallpaper", S("zoom")),
            menu_item("Tile", "win.wallpaper", "wallpaper", S("wallpaper")),
            menu_item("Center", "win.wallpaper", "wallpaper", S("centered")),
        ])
        self.recent_menu = Gtk.Menu()

        def submenu(label, icon_name, sub):
            item = menu_item(label, icon_name=icon_name)
            item.set_submenu(sub)
            return item

        recent_item = submenu("Recent pictures", "open", self.recent_menu)
        menu = build_menu([
            menu_item("New", "win.new", "new", accel="Ctrl+N"),
            menu_item("Open…", "win.open", "open", accel="Ctrl+O"),
            recent_item,
            menu_item("Save", "win.save", "save", accel="Ctrl+S"),
            submenu("Save as", "save_as", save_as),
            None,
            submenu("Print", "print", print_menu),
            None,
            submenu("Set as desktop background", "wallpaper", wallpaper),
            None,
            menu_item("Properties", "win.properties", "properties", accel="Ctrl+E"),
            None,
            menu_item("About Paintbrush", "win.about", "about"),
            None,
            menu_item("Exit", "win.close", "exit", accel="Alt+F4"),
        ])
        menu.connect("show", lambda *_: self._fill_recent())
        return menu

    def _fill_recent(self):
        for child in self.recent_menu.get_children():
            self.recent_menu.remove(child)
        recent = self.editor.settings["recent_files"]
        if not recent:
            item = Gtk.MenuItem(label="(none)")
            item.set_sensitive(False)
            self.recent_menu.append(item)
        for i, path in enumerate(recent):
            item = Gtk.MenuItem(label="%d  %s" % (i + 1, path))
            item.set_action_name("win.open-recent")
            item.set_action_target_value(S(path))
            self.recent_menu.append(item)
        self.recent_menu.show_all()

    # --- home ----------------------------------------------------------------------
    def _home_page(self):
        page = RibbonPage()
        page.set_size_request(-1, 92)

        # Clipboard
        clip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        clip.pack_start(big_button("paste", "Paste", "win.paste", "Paste (Ctrl+V)"), False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(small_button("cut", "Cut", "win.cut", "Cut (Ctrl+X)"), False, False, 0)
        col.pack_start(small_button("copy", "Copy", "win.copy", "Copy (Ctrl+C)"), False, False, 0)
        col.pack_start(small_button("paste_from", "Paste from", "win.paste-from"), False, False, 0)
        clip.pack_start(col, False, False, 0)
        page.add_group("Clipboard", clip, "paste", 0)

        # Image
        img = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        self.transparent_item = check_item(
            "Transparent selection", lambda: self.editor.transparent_selection,
            lambda v: self.window.change_action_state("transparent-selection", GLib.Variant("b", v)))
        select_menu = build_menu([
            menu_item("Rectangular selection", "win.tool", "select_rect", S("select")),
            menu_item("Free-form selection", "win.tool", "select_free", S("freeselect")),
            None,
            menu_item("Select all", "win.select-all", "select_all", accel="Ctrl+A"),
            menu_item("Invert selection", "win.invert-selection", "select_invert"),
            menu_item("Delete", "win.delete", "select_delete", accel="Del"),
            None,
            self.transparent_item,
        ])
        select_menu.connect("show", lambda *_: self.transparent_item.sync())
        sel_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.select_top = Gtk.ToggleButton()
        self.select_icon_box = Gtk.Box()
        self.select_top.add(self.select_icon_box)
        self.select_top.set_tooltip_text("Select")
        self.select_top.connect("clicked", self._on_select_top)
        sel_col.pack_start(self.select_top, False, False, 0)
        sel_btn = Gtk.MenuButton()
        sel_btn.set_use_popover(False)
        lbl = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        lbl.pack_start(Gtk.Label(label="Select"), False, False, 0)
        lbl.pack_start(icon("dropdown", 16) if _icons else Gtk.Label(label="▾"), False, False, 0)
        sel_btn.add(lbl)
        sel_btn.set_popup(select_menu)
        sel_col.pack_start(sel_btn, False, False, 0)
        img.pack_start(sel_col, False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(small_button("crop", "Crop", "win.crop", "Crop (Ctrl+Shift+X)"), False, False, 0)
        col.pack_start(small_button("resize", "Resize", "win.resize", "Resize and skew (Ctrl+W)"),
                       False, False, 0)
        rotate_menu = build_menu([
            menu_item("Rotate right 90°", "win.rotate", "rotate_right", I(90)),
            menu_item("Rotate left 90°", "win.rotate", "rotate_left", I(270)),
            menu_item("Rotate 180°", "win.rotate", "rotate_180", I(180)),
            menu_item("Flip vertical", "win.flip-vertical", "flip_vertical"),
            menu_item("Flip horizontal", "win.flip-horizontal", "flip_horizontal"),
        ])
        col.pack_start(small_menu_button("rotate", "Rotate", rotate_menu), False, False, 0)
        img.pack_start(col, False, False, 0)
        page.add_group("Image", img, "select_rect", 1)

        # Tools
        tools = Gtk.Grid(row_spacing=1, column_spacing=1)
        tools.set_valign(Gtk.Align.CENTER)
        spec = [("pencil", "pencil", "Pencil"), ("fill", "fill", "Fill with color"),
                ("text", "text", "Text"), ("eraser", "eraser", "Eraser"),
                ("picker", "picker", "Color picker"), ("magnifier", "magnifier", "Magnifier")]
        for i, (tool, icon_name, tip) in enumerate(spec):
            b = Gtk.ToggleButton()
            b.add(icon(icon_name, 16))
            b.set_action_name("win.tool")
            b.set_action_target_value(S(tool))
            b.set_tooltip_text(tip)
            b.set_size_request(26, 24)
            tools.attach(b, i % 3, i // 3, 1, 1)
        page.add_group("Tools", tools, "pencil", 3)

        # Brushes
        brush_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.brush_top = Gtk.ToggleButton()
        self.brush_icon_box = Gtk.Box()
        self.brush_top.add(self.brush_icon_box)
        self.brush_top.set_tooltip_text("Brushes")
        self.brush_top.connect("clicked", self._on_brush_top)
        brush_box.pack_start(self.brush_top, False, False, 0)
        brush_menu = build_menu([menu_item(label, "win.brush", kind, S(kind))
                                 for kind, label in BRUSHES])
        bm = Gtk.MenuButton()
        bm.set_use_popover(False)
        lbl = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        lbl.pack_start(Gtk.Label(label="Brushes"), False, False, 0)
        lbl.pack_start(icon("dropdown", 16) if _icons else Gtk.Label(label="▾"), False, False, 0)
        bm.add(lbl)
        bm.set_popup(brush_menu)
        brush_box.pack_start(bm, False, False, 0)
        page.add_group("Brushes", brush_box, "brushes", None)

        # Shapes
        shapes_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        gallery = Gtk.Grid()
        gallery.get_style_context().add_class("gallery")
        gallery.set_valign(Gtk.Align.START)
        for i, (kind, label) in enumerate(shapes.SHAPES):
            b = Gtk.ToggleButton()
            b.add(InkImage(18, 18, self._gallery_painter(kind)))
            b.set_action_name("win.shape")
            b.set_action_target_value(S(kind))
            b.set_tooltip_text(label)
            gallery.attach(b, i % 8, i // 8, 1, 1)
        shapes_box.pack_start(gallery, False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outline_menu = build_menu([menu_item(label, "win.outline", None, S(key))
                                   for key, label in shapes.STYLES])
        fill_menu = build_menu([menu_item(label, "win.fill", None, S(key))
                                for key, label in shapes.FILL_STYLES])
        col.pack_start(small_menu_button("outline", "Outline", outline_menu, "Shape outline"),
                       False, False, 0)
        col.pack_start(small_menu_button("shape_fill", "Fill", fill_menu, "Shape fill"),
                       False, False, 0)
        shapes_box.pack_start(col, False, False, 0)
        page.add_group("Shapes", shapes_box, "shapes", 2)

        # Size
        self.size_menu = Gtk.Menu()
        self.size_image_box = Gtk.Box()
        self.size_button = Gtk.MenuButton()
        self.size_button.set_use_popover(False)
        size_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        size_content.pack_start(self.size_image_box, False, False, 0)
        size_content.pack_start(Gtk.Label(label="Size"), False, False, 0)
        size_content.pack_start(icon("dropdown", 16) if _icons else Gtk.Label(label="▾"),
                                False, False, 0)
        self.size_button.add(size_content)
        self.size_button.set_popup(self.size_menu)
        self.size_button.set_valign(Gtk.Align.START)
        self.size_button.set_tooltip_text("Size (Ctrl+Plus / Ctrl+Minus)")
        page.add_group("Size", self.size_button, "size", None)

        # Colors
        page.add_group("Colors", ColorsGroup(self.window, self.editor), "edit_colors", 4,
                       ColorIndicator(self.editor))
        return page

    # set_active() on a GtkToggleButton emits "clicked", so both handlers
    # ignore the clicks caused by _sync_tool_widgets itself.
    def _on_select_top(self, btn):
        if self._syncing:
            return
        if self.editor.tool_name not in ("select", "freeselect"):
            self.window.change_action_state("tool", S(self._last_select))
        self._sync_tool_widgets()

    def _on_brush_top(self, btn):
        if self._syncing:
            return
        if self.editor.tool_name != "brush":
            self.window.change_action_state("tool", S("brush"))
        self._sync_tool_widgets()

    _last_select = "select"
    _syncing = False

    def _sync_tool_widgets(self):
        if self._syncing:
            return
        self._syncing = True
        ed = self.editor
        if ed.tool_name in ("select", "freeselect"):
            self._last_select = ed.tool_name
        for box, name in ((self.select_icon_box,
                           "select_free" if self._last_select == "freeselect" else "select_rect"),
                          (self.brush_icon_box, ed.brush_kind)):
            for child in box.get_children():
                box.remove(child)
            box.pack_start(icon(name, 32), True, True, 0)
            box.show_all()
        self.select_top.set_active(ed.tool_name in ("select", "freeselect"))
        self.brush_top.set_active(ed.tool_name == "brush")
        self._rebuild_size()
        self._syncing = False

    @staticmethod
    def _gallery_painter(kind):
        def paint(cr, rgba, w, h, _scale):
            cr.translate((w - 18) // 2, (h - 18) // 2)
            shapes.gallery_icon(cr, kind, 18, rgba)
        return paint

    def _size_preview(self, width, length=40, height=None):
        height = height or max(12, width + 4)

        def paint(cr, rgba, w, h, _scale):
            cr.set_source_rgba(*rgba)
            cr.rectangle((w - length) // 2, (h - width) // 2, length, width)
            cr.fill()

        return InkImage(length, height, paint)

    def _rebuild_size(self):
        sizes = self.editor.sizes()
        for child in self.size_image_box.get_children():
            self.size_image_box.remove(child)
        if not sizes:
            self.size_button.set_sensitive(False)
            self.size_image_box.pack_start(icon("size", 32), True, True, 0)
            self.size_image_box.show_all()
            return
        self.size_button.set_sensitive(True)
        current = self.editor.line_width()
        self.size_image_box.pack_start(self._size_preview(min(current, 12), 32, 32), True, True, 0)
        self.size_image_box.show_all()
        for child in self.size_menu.get_children():
            self.size_menu.remove(child)
        for i, px in enumerate(sizes):
            item = menu_item("%dpx" % px, "win.size", target=I(i),
                             image=self._size_preview(min(px, 16), 60, 20))
            self.size_menu.append(item)
        self.size_menu.show_all()

    # --- view ------------------------------------------------------------------------
    def _view_page(self):
        page = RibbonPage()
        zoom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        zoom.pack_start(big_button("zoom_in", "Zoom\nin", "win.zoom-in", "Zoom in (Ctrl+PgUp)"),
                        False, False, 0)
        zoom.pack_start(big_button("zoom_out", "Zoom\nout", "win.zoom-out",
                                   "Zoom out (Ctrl+PgDn)"), False, False, 0)
        zoom.pack_start(big_button("zoom_100", "100%", "win.zoom-100", "100%"), False, False, 0)
        page.add_group("Zoom", zoom, "zoom_in", 3)

        show = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for label, action in (("Rulers", "win.rulers"), ("Gridlines", "win.gridlines"),
                              ("Status bar", "win.statusbar")):
            cb = Gtk.CheckButton(label=label)
            cb.set_action_name(action)
            show.pack_start(cb, False, False, 0)
        page.add_group("Show or hide", show, "rulers", 2)

        display = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        display.pack_start(big_button("fullscreen", "Full\nscreen", "win.fullscreen",
                                      "Full screen (F11)"), False, False, 0)
        display.pack_start(big_button("thumbnail", "Thumbnail", "win.thumbnail", toggle=True),
                           False, False, 0)
        page.add_group("Display", display, "fullscreen", 1)

        look = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for mode, icon_name, label, tip in (
                ("auto", "theme_auto", "Automatic", "Light or dark, following the desktop"),
                ("light", "theme_light", "Light", "Always light"),
                ("dark", "theme_dark", "Dark", "Always dark")):
            look.pack_start(small_button(icon_name, label, "app.appearance", tip, toggle=True,
                                         target=S(mode)), False, False, 0)
        page.add_group("Appearance", look, "theme_auto", 0)
        return page

    # --- text -------------------------------------------------------------------------
    def _text_page(self):
        page = RibbonPage()
        font = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
        self.family_combo = Gtk.ComboBoxText.new_with_entry()
        families = sorted({f.get_name() for f in PangoCairo.FontMap.get_default().list_families()},
                          key=str.lower)
        self.families = set(families)
        for name in families:
            self.family_combo.append_text(name)
        self.family_combo.get_child().set_width_chars(16)
        self.family_combo.connect("changed", self._on_family)
        row.pack_start(self.family_combo, False, False, 0)
        self.size_combo = Gtk.ComboBoxText.new_with_entry()
        for s in (8, 9, 10, 11, 12, 14, 16, 18, 20, 22, 24, 26, 28, 36, 48, 72):
            self.size_combo.append_text(str(s))
        self.size_combo.get_child().set_width_chars(3)
        self.size_combo.connect("changed", self._on_point_size)
        row.pack_start(self.size_combo, False, False, 0)
        font.pack_start(row, False, False, 0)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=1)
        for icon_name, action, tip in (("bold", "win.text-bold", "Bold (Ctrl+B)"),
                                       ("italic", "win.text-italic", "Italic (Ctrl+I)"),
                                       ("underline", "win.text-underline", "Underline (Ctrl+U)"),
                                       ("strikeout", "win.text-strikeout", "Strikethrough")):
            b = Gtk.ToggleButton()
            b.add(icon(icon_name, 16))
            b.set_action_name(action)
            b.set_tooltip_text(tip)
            row.pack_start(b, False, False, 0)
        font.pack_start(row, False, False, 0)
        page.add_group("Font", font, "text", 2)

        bg = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        bg.pack_start(small_button("opaque", "Opaque", "win.text-background", toggle=True,
                                   target=S("opaque")), False, False, 0)
        bg.pack_start(small_button("transparent", "Transparent", "win.text-background",
                                   toggle=True, target=S("transparent")), False, False, 0)
        page.add_group("Background", bg, "opaque", 0)
        page.add_group("Colors", ColorsGroup(self.window, self.editor), "edit_colors", 1,
                       ColorIndicator(self.editor))
        self.editor.connect("options-changed", lambda *_: self._sync_text())
        self._sync_text()
        return page

    def _sync_text(self):
        st = self.editor.settings
        self._syncing_text = True
        entry = self.family_combo.get_child()
        if entry.get_text() != st["text_typeface"]:
            entry.set_text(st["text_typeface"])
        if self.size_combo.get_child().get_text() != str(st["text_point_size"]):
            self.size_combo.get_child().set_text(str(st["text_point_size"]))
        self._syncing_text = False

    _syncing_text = False

    def _on_family(self, combo):
        if self._syncing_text:
            return
        name = combo.get_child().get_text().strip()
        if name in self.families:
            self.editor.settings["text_typeface"] = name
            self.editor.tool.options_changed()

    def _on_point_size(self, combo):
        if self._syncing_text:
            return
        try:
            value = int(float(combo.get_child().get_text()))
        except ValueError:
            return
        if 1 <= value <= 999:
            self.editor.settings["text_point_size"] = value
            self.editor.tool.options_changed()

    def _on_text_editing(self, _editor, editing):
        if editing:
            self.text_page.show()
            self.notebook.set_current_page(self.notebook.page_num(self.text_page))
        else:
            if self.notebook.get_current_page() == self.notebook.page_num(self.text_page):
                self.notebook.set_current_page(0)
            self.text_page.hide()
