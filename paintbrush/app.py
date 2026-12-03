"""Application and main window."""

import os
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("PangoCairo", "1.0")
gi.require_version("GdkPixbuf", "2.0")

import cairo  # noqa: E402
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402

from . import __version__, dialogs, imageops, theme  # noqa: E402
from .canvas import CanvasArea  # noqa: E402
from .document import Document  # noqa: E402
from .editor import Editor  # noqa: E402
from .panels import FullscreenView, StatusBar, ThumbnailWindow  # noqa: E402
from .ribbon import Ribbon, icon  # noqa: E402
from .settings import Settings  # noqa: E402

APP_ID = "io.github.paintbrush_linux.Paintbrush"
APP_NAME = "Paintbrush"

ACCELS = {
    "win.new": ["<Control>n"],
    "win.open": ["<Control>o"],
    "win.save": ["<Control>s"],
    "win.save-as('')": ["F12"],
    "win.print": ["<Control>p"],
    "win.properties": ["<Control>e"],
    "win.undo": ["<Control>z"],
    "win.redo": ["<Control>y", "<Control><Shift>z"],
    "win.cut": ["<Control>x"],
    "win.copy": ["<Control>c"],
    "win.paste": ["<Control>v"],
    "win.select-all": ["<Control>a"],
    "win.delete": ["Delete"],
    "win.crop": ["<Control><Shift>x"],
    "win.resize": ["<Control>w"],
    "win.invert-colors": ["<Control><Shift>i"],
    "win.rulers": ["<Control>r"],
    "win.gridlines": ["<Control>g"],
    "win.fullscreen": ["F11"],
    "win.zoom-in": ["<Control>Page_Up"],
    "win.zoom-out": ["<Control>Page_Down"],
    "win.zoom-100": ["<Control>0"],
    "win.size-up": ["<Control>plus", "<Control>KP_Add", "<Control>equal"],
    "win.size-down": ["<Control>minus", "<Control>KP_Subtract"],
}

WALLPAPER_SCHEMAS = [
    ("org.cinnamon.desktop.background", "picture-uri", True),
    ("org.gnome.desktop.background", "picture-uri", True),
    ("org.mate.background", "picture-filename", False),
]


def surface_to_pixbuf(surf):
    return Gdk.pixbuf_get_from_surface(surf, 0, 0, surf.get_width(), surf.get_height())


def pixbuf_to_surface(pixbuf):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, pixbuf.get_width(), pixbuf.get_height())
    cr = cairo.Context(surf)
    Gdk.cairo_set_source_pixbuf(cr, pixbuf, 0, 0)
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.paint()
    surf.flush()
    return surf


class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, app, settings):
        super().__init__(application=app)
        self.settings = settings
        self.editor = ed = Editor(settings)
        self.active_color = 1
        self.thumbnail = None
        self.page_setup = None
        self.print_settings = None
        self.set_default_size(settings["window_width"], settings["window_height"])
        if settings["window_maximized"]:
            self.maximize()
        if _have_icons():
            from . import icons
            self.set_icon_list([icons.icon_pixbuf("app", s) for s in (16, 32, 48, 128)])

        self._make_actions()
        self._make_headerbar()

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.ribbon = Ribbon(self, ed)
        box.pack_start(self.ribbon, False, False, 0)
        self.canvas = CanvasArea(ed)
        box.pack_start(self.canvas, True, True, 0)
        self.statusbar = StatusBar(ed)
        box.pack_start(self.statusbar, False, False, 0)
        self.add(box)

        ed.context_menu_cb = self._context_menu
        for sig in ("document-changed", "image-changed", "history-changed", "selection-changed",
                    "tool-changed"):
            ed.connect(sig, lambda *_: self._sync())
        ed.connect("tool-changed", lambda *_: self._sync_states())
        ed.connect("options-changed", lambda *_: self._sync_states())

        self.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        self.drag_dest_add_uri_targets()
        self.connect("drag-data-received", self._on_drop)
        self.connect("delete-event", self._on_delete)
        self.connect("window-state-event", self._on_window_state)

        self.show_all()
        self.canvas.set_rulers_visible(settings["show_rulers"])
        self.canvas.set_grid_visible(settings["show_grid"])
        self.statusbar.set_visible(settings["show_status_bar"])
        self._sync()
        self._sync_states()
        self.canvas.view.grab_focus()
        if settings["show_thumbnail"]:
            self.change_action_state("thumbnail", GLib.Variant("b", True))

    # --- chrome ---------------------------------------------------------------------
    def _make_headerbar(self):
        hb = Gtk.HeaderBar()
        hb.set_show_close_button(True)
        self.headerbar = hb
        qat = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        for name, action, tip in (("save", "win.save", "Save (Ctrl+S)"),
                                  ("undo", "win.undo", "Undo (Ctrl+Z)"),
                                  ("redo", "win.redo", "Redo (Ctrl+Y)")):
            btn = Gtk.Button()
            btn.add(icon(name, 16))
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.set_action_name(action)
            btn.set_tooltip_text(tip)
            btn.set_valign(Gtk.Align.CENTER)
            qat.pack_start(btn, False, False, 0)
        hb.pack_start(icon("app", 24))
        hb.pack_start(qat)
        self.set_titlebar(hb)

    def _update_title(self):
        title = "%s - %s" % (self.editor.doc.title, APP_NAME)
        self.set_title(title)
        self.headerbar.set_title(title)

    # --- actions ---------------------------------------------------------------------
    def _make_actions(self):
        simple = {
            "new": self.on_new, "open": self.on_open, "save": self.on_save,
            "print": lambda: self._print(Gtk.PrintOperationAction.PRINT_DIALOG),
            "print-preview": lambda: self._print(Gtk.PrintOperationAction.PREVIEW),
            "page-setup": self.on_page_setup, "properties": self.on_properties,
            "about": self.on_about, "close": self.close,
            "undo": self.editor.undo, "redo": self.editor.redo,
            "cut": self.on_cut, "copy": self.on_copy, "paste": self.on_paste,
            "paste-from": self.on_paste_from, "select-all": self.editor.select_all,
            "invert-selection": self.editor.invert_selection, "delete": self.on_delete,
            "crop": self.editor.crop, "resize": self.on_resize,
            "flip-vertical": self.editor.flip_vertical,
            "flip-horizontal": self.editor.flip_horizontal,
            "invert-colors": self.editor.invert_colors,
            "zoom-in": lambda: self.editor.zoom_step(1), "zoom-out": lambda: self.editor.zoom_step(-1),
            "zoom-100": lambda: self.editor.set_zoom(1.0), "fullscreen": self.on_fullscreen,
            "edit-colors": self.on_edit_colors,
            "size-up": lambda: self.editor.step_size(1),
            "size-down": lambda: self.editor.step_size(-1),
        }
        for name, cb in simple.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, cb=cb: cb())
            self.add_action(action)
        with_param = {
            "save-as": ("s", self.on_save_as), "open-recent": ("s", self.open_path),
            "wallpaper": ("s", self.on_wallpaper), "rotate": ("i", self.editor.rotate),
        }
        for name, (vt, cb) in with_param.items():
            action = Gio.SimpleAction.new(name, GLib.VariantType.new(vt))
            action.connect("activate", lambda _a, p, cb=cb: cb(p.unpack()))
            self.add_action(action)

        ed, st = self.editor, self.settings
        stateful = {
            "tool": GLib.Variant("s", ed.tool_name),
            "brush": GLib.Variant("s", ed.brush_kind),
            "shape": GLib.Variant("s", ed.shape_kind),
            "outline": GLib.Variant("s", ed.outline_style),
            "fill": GLib.Variant("s", ed.fill_style),
            "size": GLib.Variant("i", 0),
            "active-color": GLib.Variant("i", 1),
            "transparent-selection": GLib.Variant("b", False),
            "rulers": GLib.Variant("b", st["show_rulers"]),
            "gridlines": GLib.Variant("b", st["show_grid"]),
            "statusbar": GLib.Variant("b", st["show_status_bar"]),
            "thumbnail": GLib.Variant("b", False),
            "text-bold": GLib.Variant("b", st["text_bold"]),
            "text-italic": GLib.Variant("b", st["text_italic"]),
            "text-underline": GLib.Variant("b", st["text_underline"]),
            "text-strikeout": GLib.Variant("b", st["text_strikeout"]),
            "text-background": GLib.Variant("s", "opaque" if st["text_opaque"] else "transparent"),
        }
        for name, state in stateful.items():
            if state.get_type_string() == "b":
                action = Gio.SimpleAction.new_stateful(name, None, state)
                action.connect("activate", lambda a, _p: a.change_state(
                    GLib.Variant("b", not a.get_state().unpack())))
            else:
                action = Gio.SimpleAction.new_stateful(name, state.get_type(), state)
            action.connect("change-state", self._on_change_state)
            self.add_action(action)
        app = self.get_application()
        for action, accels in ACCELS.items():
            app.set_accels_for_action(action, accels)

    def _on_change_state(self, action, value):
        name = action.get_name()
        v = value.unpack()
        ed, st = self.editor, self.settings
        if name == "tool":
            ed.set_tool(v)
        elif name == "brush":
            ed.set_brush(v)
        elif name == "shape":
            ed.set_shape(v)
        elif name == "outline":
            ed.set_outline_style(v)
        elif name == "fill":
            ed.set_fill_style(v)
        elif name == "size":
            ed.set_size_index(v)
        elif name == "active-color":
            self.active_color = v
        elif name == "transparent-selection":
            ed.transparent_selection = v
            ed.invalidate()
        elif name == "rulers":
            st["show_rulers"] = v
            self.canvas.set_rulers_visible(v)
        elif name == "gridlines":
            st["show_grid"] = v
            self.canvas.set_grid_visible(v)
        elif name == "statusbar":
            st["show_status_bar"] = v
            self.statusbar.set_visible(v)
        elif name == "thumbnail":
            st["show_thumbnail"] = v
            if v and self.thumbnail is None:
                self.thumbnail = ThumbnailWindow(self, ed, self.canvas, lambda: self.change_action_state(
                    "thumbnail", GLib.Variant("b", False)))
            elif not v and self.thumbnail is not None:
                self.thumbnail.destroy()
                self.thumbnail = None
        elif name.startswith("text-"):
            if name == "text-background":
                st["text_opaque"] = v == "opaque"
            else:
                st[name.replace("-", "_")] = v
            ed.tool.options_changed()
        action.set_state(value)
        self._sync_states()

    def _set_state(self, name, value):
        action = self.lookup_action(name)
        if action.get_state() != value:
            action.set_state(value)

    def _sync_states(self):
        ed, st = self.editor, self.settings
        self._set_state("tool", GLib.Variant("s", ed.tool_name))
        self._set_state("brush", GLib.Variant("s", ed.brush_kind))
        self._set_state("shape", GLib.Variant("s", ed.shape_kind if ed.tool_name == "shape" else ""))
        self._set_state("outline", GLib.Variant("s", ed.outline_style))
        self._set_state("fill", GLib.Variant("s", ed.fill_style))
        key = ed.size_key()
        self._set_state("size", GLib.Variant("i", ed.size_index[key] if key else -1))
        self._set_state("active-color", GLib.Variant("i", self.active_color))
        for name in ("bold", "italic", "underline", "strikeout"):
            self._set_state("text-" + name, GLib.Variant("b", st["text_" + name]))
        self._set_state("text-background",
                        GLib.Variant("s", "opaque" if st["text_opaque"] else "transparent"))

    def _sync(self):
        ed = self.editor
        has_sel = ed.selection is not None
        for name, enabled in (("undo", ed.can_undo()), ("redo", ed.can_redo()),
                              ("cut", has_sel), ("copy", has_sel), ("crop", has_sel),
                              ("delete", has_sel or ed.tool_name == "text")):
            self.lookup_action(name).set_enabled(enabled)
        self._update_title()

    # --- keyboard ---------------------------------------------------------------------
    def do_key_press_event(self, event):
        focus = self.get_focus()
        # Typing goes to a text field, or to a collapsed ribbon group's
        # drop-down while it is open, rather than to the tool.
        if isinstance(focus, (Gtk.Entry, Gtk.SpinButton)) or (
                focus is not None and focus.get_ancestor(Gtk.Popover) is not None):
            if self.propagate_key_event(event):
                return True
            return Gtk.ApplicationWindow.do_key_press_event(self, event)
        if self.editor.tool.key_press(event):
            return True
        if event.keyval == Gdk.KEY_Escape and self.editor.has_pending():
            self.editor.commit_pending()
            return True
        return Gtk.ApplicationWindow.do_key_press_event(self, event)

    # --- files -------------------------------------------------------------------------
    def maybe_save(self):
        """Ask about unsaved changes. Returns False if the user cancelled."""
        self.editor.commit_pending()
        if not self.editor.doc.modified:
            return True
        answer = dialogs.ask_save_changes(self, self.editor.doc.title)
        if answer == "cancel":
            return False
        if answer == "save":
            return self.on_save()
        return True

    def on_new(self):
        if self.maybe_save():
            self.editor.set_document(Document(self.settings["bmp_width"], self.settings["bmp_height"]))

    def _filters(self, chooser, for_open=True):
        if for_open:
            f = Gtk.FileFilter()
            f.set_name("All Picture Files")
            for ext in imageops.OPEN_EXTENSIONS:
                f.add_pattern("*." + ext)
                f.add_pattern("*." + ext.upper())
            chooser.add_filter(f)
        for label, _key, exts in imageops.SAVE_FORMATS:
            f = Gtk.FileFilter()
            f.set_name(label)
            for ext in exts:
                f.add_pattern("*." + ext)
                f.add_pattern("*." + ext.upper())
            chooser.add_filter(f)
        if for_open:
            f = Gtk.FileFilter()
            f.set_name("All Files")
            f.add_pattern("*")
            chooser.add_filter(f)

    def on_open(self):
        if not self.maybe_save():
            return
        chooser = Gtk.FileChooserNative.new("Open", self, Gtk.FileChooserAction.OPEN, "_Open", "_Cancel")
        self._filters(chooser)
        if self.editor.doc.path:
            chooser.set_current_folder(os.path.dirname(self.editor.doc.path))
        if chooser.run() == Gtk.ResponseType.ACCEPT:
            self.load_file(chooser.get_filename())
        chooser.destroy()

    def open_path(self, path):
        if self.maybe_save():
            self.load_file(path)

    def load_file(self, path):
        try:
            doc = Document.open(path)
        except Exception as exc:  # unreadable, unsupported or corrupt file
            dialogs.error(self, "Paintbrush cannot read this file.",
                          "%s\n\n%s" % (path, exc))
            return False
        self.editor.set_document(doc)
        self.settings.add_recent(path)
        self.settings.save()
        return True

    def on_save(self):
        doc = self.editor.doc
        if not doc.path:
            return self.on_save_as("")
        return self._write(doc.path, doc.format)

    def _write(self, path, fmt):
        ed = self.editor
        ed.commit_pending()
        doc = ed.doc
        if fmt in ("bmp8", "bmp4", "bmp1", "gif") and doc.format != fmt:
            if not dialogs.confirm(self, "Saving into this format may reduce the picture's colors.",
                                   "Colors outside the format's palette will be approximated.",
                                   "Save"):
                return False
        try:
            doc.save(path, fmt)
        except Exception as exc:
            dialogs.error(self, "The picture could not be saved.", "%s\n\n%s" % (path, exc))
            return False
        if fmt == "bmp1":
            doc.monochrome = True
        self.settings.add_recent(path)
        self.settings.save()
        ed.emit("document-changed")
        self._sync()
        return True

    def on_save_as(self, fmt):
        doc = self.editor.doc
        chooser = Gtk.FileChooserNative.new("Save As", self, Gtk.FileChooserAction.SAVE, "_Save", "_Cancel")
        chooser.set_do_overwrite_confirmation(True)
        self._filters(chooser, for_open=False)
        filters = chooser.list_filters()
        fmt = fmt or doc.format or "png"
        keys = [key for _l, key, _e in imageops.SAVE_FORMATS]
        if fmt in keys:
            chooser.set_filter(filters[keys.index(fmt)])
        ext = imageops.SAVE_FORMATS[keys.index(fmt)][2][0] if fmt in keys else "png"
        base = os.path.splitext(doc.title)[0]
        if doc.path:
            chooser.set_current_folder(os.path.dirname(doc.path))
        else:
            pictures = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
            if pictures:
                chooser.set_current_folder(pictures)
        chooser.set_current_name("%s.%s" % (base, ext))
        ok = False
        if chooser.run() == Gtk.ResponseType.ACCEPT:
            path = chooser.get_filename()
            chosen = chooser.get_filter()
            if chosen in filters:
                fmt = keys[filters.index(chosen)]
            by_ext = imageops.format_for_extension(path)
            if by_ext is None:
                path += "." + imageops.SAVE_FORMATS[keys.index(fmt)][2][0]
            elif not (by_ext.startswith("bmp") and fmt.startswith("bmp")):
                fmt = by_ext
            ok = self._write(path, fmt)
        chooser.destroy()
        return ok

    def _on_drop(self, _widget, _ctx, _x, _y, data, _info, _time):
        uris = data.get_uris() or []
        for uri in uris:
            path, _host = GLib.filename_from_uri(uri)
            if path and os.path.isfile(path):
                self.open_path(path)
                break

    # --- clipboard ---------------------------------------------------------------------------
    def _clipboard(self):
        return Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)

    def on_copy(self):
        sel = self.editor.selection
        if sel is None:
            return
        content = sel.placed_content(self.editor.transparent_color())
        self._clipboard().set_image(surface_to_pixbuf(content))
        self._clipboard().store()

    def on_cut(self):
        if self.editor.selection is not None:
            self.on_copy()
            self.editor.delete_selection()

    def on_delete(self):
        if self.editor.selection is not None:
            self.editor.delete_selection()

    def on_paste(self):
        clip = self._clipboard()
        if self.editor.tool_name == "text" and self.editor.tool.has_pending():
            text = clip.wait_for_text()
            if text:
                self.editor.tool.insert(text)
                return
        pixbuf = clip.wait_for_image()
        if pixbuf is None:
            for uri in clip.wait_for_uris() or []:
                path, _host = GLib.filename_from_uri(uri)
                try:
                    surf, _fmt = imageops.load_image(path)
                except Exception:
                    continue
                self.paste_surface(surf)
                return
            return
        self.paste_surface(pixbuf_to_surface(pixbuf))

    def on_paste_from(self):
        chooser = Gtk.FileChooserNative.new("Paste From", self, Gtk.FileChooserAction.OPEN, "_Open", "_Cancel")
        self._filters(chooser)
        if chooser.run() == Gtk.ResponseType.ACCEPT:
            path = chooser.get_filename()
            try:
                surf, _fmt = imageops.load_image(path)
            except Exception as exc:
                dialogs.error(self, "Paintbrush cannot read this file.", "%s\n\n%s" % (path, exc))
            else:
                self.paste_surface(surf)
        chooser.destroy()

    def paste_surface(self, surf):
        ed = self.editor
        ed.commit_pending()
        doc = ed.doc
        w, h = surf.get_width(), surf.get_height()
        at = None
        if w > doc.width or h > doc.height:
            answer = dialogs.ask_enlarge(self)
            if answer == "cancel":
                return
            if answer == "yes":
                ed.resize_canvas(max(w, doc.width), max(h, doc.height))
                at = (0, 0)
        ed.paste_surface(surf, at)

    def _context_menu(self, wx, wy):
        from .ribbon import I, build_menu, menu_item
        rotate = build_menu([
            menu_item("Rotate right 90°", "win.rotate", "rotate_right", I(90)),
            menu_item("Rotate left 90°", "win.rotate", "rotate_left", I(270)),
            menu_item("Rotate 180°", "win.rotate", "rotate_180", I(180)),
            menu_item("Flip vertical", "win.flip-vertical", "flip_vertical"),
            menu_item("Flip horizontal", "win.flip-horizontal", "flip_horizontal"),
        ])
        rot_item = menu_item("Rotate", icon_name="rotate")
        rot_item.set_submenu(rotate)
        menu = build_menu([
            menu_item("Cut", "win.cut", "cut", accel="Ctrl+X"),
            menu_item("Copy", "win.copy", "copy", accel="Ctrl+C"),
            menu_item("Paste", "win.paste", "paste", accel="Ctrl+V"),
            None,
            menu_item("Crop", "win.crop", "crop"),
            menu_item("Select all", "win.select-all", "select_all", accel="Ctrl+A"),
            menu_item("Invert selection", "win.invert-selection", "select_invert"),
            menu_item("Delete", "win.delete", "select_delete", accel="Del"),
            None,
            rot_item,
            menu_item("Resize", "win.resize", "resize", accel="Ctrl+W"),
            menu_item("Invert color", "win.invert-colors", None, accel="Ctrl+Shift+I"),
        ])
        view = self.canvas.view
        menu.attach_to_widget(view, None)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(wx), int(wy), 1, 1
        menu.popup_at_rect(view.get_window(), rect, Gdk.Gravity.NORTH_WEST,
                           Gdk.Gravity.NORTH_WEST, Gtk.get_current_event())
        self._popup = menu  # keep a reference while it is shown

    # --- image -----------------------------------------------------------------------------------
    def on_resize(self):
        ed = self.editor
        sel = ed.selection
        w, h = (sel.int_rect()[2], sel.int_rect()[3]) if sel else (ed.doc.width, ed.doc.height)
        result = dialogs.ResizeDialog(self, w, h).run()
        if result:
            try:
                ed.resize_skew(*result)
            except ValueError as exc:
                dialogs.error(self, "The picture cannot be resized.", str(exc))

    def on_properties(self):
        ed = self.editor
        ed.commit_pending()
        result = dialogs.PropertiesDialog(self, ed).run()
        if not result:
            return
        st = self.settings
        st["unit_setting"] = result["unit"]
        st["bmp_width"], st["bmp_height"] = result["width"], result["height"]
        if result["mono"] and not ed.doc.monochrome:
            if not dialogs.confirm(self, "Converting to black and white is permanent.",
                                   "All colors in the picture will become black or white.",
                                   "Convert"):
                return
        ed.resize_canvas(result["width"], result["height"])
        ed.set_monochrome(result["mono"])
        st.save()

    def on_edit_colors(self):
        ed = self.editor
        current = ed.color1 if self.active_color == 1 else ed.color2
        rgb = dialogs.edit_color(self, current)
        if rgb:
            ed.set_color(self.active_color, rgb)
            ed.add_custom_color(rgb)
            self.settings.save()

    def on_fullscreen(self):
        FullscreenView(self, self.editor.flatten())

    # --- printing ---------------------------------------------------------------------------------
    def on_page_setup(self):
        self.page_setup = Gtk.print_run_page_setup_dialog(self, self.page_setup, self.print_settings)

    def _print(self, action_type):
        surf = self.editor.flatten()
        dpi = self.editor.doc.dpi
        op = Gtk.PrintOperation()
        op.set_n_pages(1)
        op.set_job_name(self.editor.doc.title)
        if self.print_settings:
            op.set_print_settings(self.print_settings)
        if self.page_setup:
            op.set_default_page_setup(self.page_setup)

        def draw_page(_op, ctx, _nr):
            cr = ctx.get_cairo_context()
            pw, ph = ctx.get_width(), ctx.get_height()
            sx, sy = ctx.get_dpi_x() / dpi, ctx.get_dpi_y() / dpi
            w, h = surf.get_width() * sx, surf.get_height() * sy
            fit = min(1.0, pw / w, ph / h)
            cr.translate((pw - w * fit) / 2, 0)
            cr.scale(sx * fit, sy * fit)
            cr.set_source_surface(surf, 0, 0)
            cr.get_source().set_filter(cairo.FILTER_GOOD)
            cr.paint()

        op.connect("draw-page", draw_page)
        try:
            result = op.run(action_type, self)
        except GLib.Error as exc:
            dialogs.error(self, "Printing failed.", exc.message)
            return
        if result == Gtk.PrintOperationResult.APPLY:
            self.print_settings = op.get_print_settings()

    # --- desktop background ----------------------------------------------------------------------
    def on_wallpaper(self, option):
        source = Gio.SettingsSchemaSource.get_default()
        schema = next(((sid, key, uri) for sid, key, uri in WALLPAPER_SCHEMAS
                       if source and source.lookup(sid, True)), None)
        if schema is None:
            dialogs.error(self, "Setting the desktop background isn't supported on this desktop.")
            return
        folder = os.path.join(GLib.get_user_data_dir(), "paintbrush")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "wallpaper.png")
        try:
            imageops.save_image(self.editor.flatten(), path, "png")
        except OSError as exc:
            dialogs.error(self, "The background picture could not be written.", str(exc))
            return
        sid, key, as_uri = schema
        gs = Gio.Settings.new(sid)
        value = GLib.filename_to_uri(path, None) if as_uri else path
        gs.set_string(key, "")  # force a refresh when the file name is unchanged
        gs.set_string(key, value)
        if sid == "org.gnome.desktop.background" and "picture-uri-dark" in gs.list_keys():
            gs.set_string("picture-uri-dark", value)
        gs.set_string("picture-options", option)
        Gio.Settings.sync()

    # --- misc ---------------------------------------------------------------------------------------
    def on_about(self):
        about = Gtk.AboutDialog(transient_for=self, modal=True)
        about.set_program_name(APP_NAME)
        about.set_version(__version__)
        about.set_comments("A simple raster painting program for Linux,\n"
                           "modelled on the classic Windows Paint.")
        if _have_icons():
            from . import icons
            about.set_logo(icons.icon_pixbuf("app", 128))
        about.run()
        about.destroy()

    def _on_window_state(self, _w, event):
        self.settings["window_maximized"] = bool(
            event.new_window_state & Gdk.WindowState.MAXIMIZED)

    def _on_delete(self, *_):
        if not self.maybe_save():
            return True
        st = self.settings
        if not st["window_maximized"]:
            w, h = self.get_size()
            st["window_width"], st["window_height"] = w, h
        st["custom_colors"] = [list(c) for c in self.editor.custom_colors]
        st.save()
        if self.thumbnail:
            self.thumbnail.destroy()
        return False


def _have_icons():
    try:
        from . import icons  # noqa: F401
        return True
    except Exception:
        return False


class Application(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_OPEN | Gio.ApplicationFlags.NON_UNIQUE)
        self.settings = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        GLib.set_application_name(APP_NAME)
        self.settings = Settings()
        self.theme = theme.Theme(self.settings["appearance"])
        self.theme.connect("changed", self._on_theme_changed)
        action = Gio.SimpleAction.new_stateful("appearance", GLib.VariantType.new("s"),
                                               GLib.Variant("s", self.theme.mode))
        action.connect("change-state", self._on_appearance)
        self.add_action(action)

    def _on_appearance(self, action, value):
        mode = value.unpack()
        if mode not in theme.MODES:
            return
        action.set_state(value)
        self.settings["appearance"] = mode
        self.settings.save()
        self.theme.set_mode(mode)

    @staticmethod
    def _on_theme_changed(_theme):
        # Widgets drawn with cairo pick their colours up on the next draw.
        for win in Gtk.Window.list_toplevels():
            win.queue_draw()

    def do_activate(self):
        MainWindow(self, self.settings).present()

    def do_open(self, files, _n, _hint):
        for f in files:
            win = MainWindow(self, self.settings)
            path = f.get_path()
            if path:
                win.load_file(path)
            win.present()


def main(argv=None):
    GLib.set_prgname("paintbrush")
    app = Application()
    return app.run(argv if argv is not None else sys.argv)
