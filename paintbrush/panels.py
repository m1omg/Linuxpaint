"""Status bar, thumbnail window and full-screen view."""

import cairo
from gi.repository import Gdk, Gtk, Pango

from . import theme
from .editor import ZOOM_LEVELS
from .layout import SimpleContainer, place


def _human(n):
    if n is None:
        return ""
    if n < 1024:
        return "Size: %dB" % n
    if n < 1024 * 1024:
        return "Size: %.1fKB" % (n / 1024)
    return "Size: %.1fMB" % (n / 1024 / 1024)


class StatusCells(SimpleContainer):
    """The status bar's text cells, each followed by a separator.

    Each cell asks for a fixed width so the columns stay put. In a narrow
    window the cells give up their empty space first, so the text stays
    whole; only then does text shrink to an ellipsis, last cell first.
    The status bar therefore never holds the window open."""

    __gtype_name__ = "PaintbrushStatusCells"

    def __init__(self):
        super().__init__()
        self.cells = []  # (label, separator, width)

    def add_cell(self, width):
        label = Gtk.Label(xalign=0)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_margin_start(8)
        sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        self.add_child(label)
        self.add_child(sep)
        self.cells.append((label, sep, width))
        return label

    def _measure(self):
        """[minimum, text, full, separator] width per cell."""
        rows = []
        for label, sep, width in self.cells:
            minimum, text = label.get_preferred_width()
            full = max(text, width + label.get_margin_start())
            rows.append([minimum, text, full, sep.get_preferred_width()[1]])
        return rows

    def do_get_preferred_width(self):
        rows = self._measure()
        return (sum(r[0] + r[3] for r in rows), sum(r[2] + r[3] for r in rows))

    def do_get_preferred_height(self):
        minimum = natural = 0
        for child in self.get_children():
            m, n = child.get_preferred_height()
            minimum, natural = max(minimum, m), max(natural, n)
        return minimum, natural

    @staticmethod
    def share(rows, width):
        """Cell widths for `width` pixels (separators included)."""
        widths = [r[0] for r in rows]
        spare = width - sum(r[0] + r[3] for r in rows)
        for i, row in enumerate(rows):  # whole text, first cells first
            give = max(0, min(spare, row[1] - widths[i]))
            widths[i] += give
            spare -= give
        waiting = [i for i, row in enumerate(rows) if widths[i] < row[2]]
        while spare > 0 and waiting:  # then the empty space, shared evenly
            each = max(1, spare // len(waiting))
            for i in list(waiting):
                give = min(each, rows[i][2] - widths[i], spare)
                widths[i] += give
                spare -= give
                if widths[i] >= rows[i][2]:
                    waiting.remove(i)
        return widths

    def do_size_allocate(self, allocation):
        self.set_allocation(allocation)
        rows = self._measure()
        x = allocation.x
        for (label, sep, _w), row, width in zip(self.cells, rows,
                                                self.share(rows, allocation.width)):
            place(label, x, allocation.y, width, allocation.height)
            x += width
            place(sep, x, allocation.y, row[3], allocation.height)
            x += row[3]


class StatusBar(Gtk.Box):
    def __init__(self, editor):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.editor = editor
        self.get_style_context().add_class("statusbar")
        self.set_size_request(-1, 26)
        cells = StatusCells()
        self.pos = cells.add_cell(150)
        self.sel = cells.add_cell(150)
        self.size = cells.add_cell(150)
        self.file = cells.add_cell(130)
        self.pack_start(cells, False, False, 0)
        self.pack_start(Gtk.Box(), True, True, 0)
        self.zoom_label = Gtk.Label(label="100%")
        self.zoom_label.set_width_chars(6)
        self.pack_start(self.zoom_label, False, False, 4)
        minus = Gtk.Button(label="−")
        minus.set_relief(Gtk.ReliefStyle.NONE)
        minus.set_tooltip_text("Zoom out")
        minus.connect("clicked", lambda *_: editor.zoom_step(-1))
        self.pack_start(minus, False, False, 0)
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, len(ZOOM_LEVELS) - 1, 1)
        self.scale.set_draw_value(False)
        self.scale.set_size_request(130, -1)
        self.scale.set_round_digits(0)
        self.scale.connect("value-changed", self._on_scale)
        self.pack_start(self.scale, False, False, 0)
        plus = Gtk.Button(label="+")
        plus.set_relief(Gtk.ReliefStyle.NONE)
        plus.set_tooltip_text("Zoom in")
        plus.connect("clicked", lambda *_: editor.zoom_step(1))
        self.pack_start(plus, False, False, 6)
        self.busy = False
        for sig in ("status-changed", "document-changed", "image-changed"):
            editor.connect(sig, lambda *_: self.refresh())
        editor.connect("zoom-changed", lambda *_: self.refresh_zoom())
        self.refresh()
        self.refresh_zoom()

    def refresh(self):
        ed = self.editor
        self.pos.set_text("⌖  %d, %dpx" % ed.status_pos if ed.status_pos else "")
        self.sel.set_text("⬚  %d × %dpx" % ed.status_size if ed.status_size else "")
        self.size.set_text("▭  %d × %dpx" % (ed.doc.width, ed.doc.height))
        self.file.set_text(_human(ed.doc.file_size) if ed.doc.path else "")

    def refresh_zoom(self):
        z = self.editor.zoom
        self.zoom_label.set_text(("%g%%" % (z * 100)))
        self.busy = True
        idx = min(range(len(ZOOM_LEVELS)), key=lambda i: abs(ZOOM_LEVELS[i] - z))
        self.scale.set_value(idx)
        self.busy = False

    def _on_scale(self, scale):
        if self.busy:
            return
        self.editor.set_zoom(ZOOM_LEVELS[int(round(scale.get_value()))])


class ThumbnailWindow(Gtk.Window):
    """Whole picture at a glance; the red frame is the visible area."""

    def __init__(self, parent, editor, canvas_area, on_close):
        super().__init__(title="Thumbnail", transient_for=parent)
        self.editor = editor
        self.area = canvas_area
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.set_default_size(220, 160)
        self.set_skip_taskbar_hint(True)
        self.drawing = Gtk.DrawingArea()
        self.drawing.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_MOTION_MASK)
        self.drawing.connect("draw", self._draw)
        self.drawing.connect("button-press-event", self._jump)
        self.drawing.connect("motion-notify-event", self._jump)
        self.add(self.drawing)
        self.handlers = [editor.connect(s, lambda *_: self.drawing.queue_draw())
                         for s in ("image-changed", "document-changed", "zoom-changed",
                                   "selection-changed")]
        scroller = canvas_area.scroller
        self.adj_handlers = [(adj, adj.connect("value-changed", lambda *_: self.drawing.queue_draw()))
                             for adj in (scroller.get_hadjustment(), scroller.get_vadjustment())]
        self.connect("delete-event", lambda *_: on_close() or True)
        self.connect("destroy", self._on_destroy)
        self.show_all()

    def _on_destroy(self, *_):
        for h in self.handlers:
            self.editor.disconnect(h)
        for adj, h in self.adj_handlers:
            adj.disconnect(h)

    def _layout(self):
        alloc = self.drawing.get_allocation()
        doc = self.editor.doc
        s = min(alloc.width / doc.width, alloc.height / doc.height, 1.0)
        ox = (alloc.width - doc.width * s) / 2
        oy = (alloc.height - doc.height * s) / 2
        return s, ox, oy

    def _draw(self, _widget, cr):
        cr.set_source_rgba(*theme.color("workspace"))
        cr.paint()
        s, ox, oy = self._layout()
        doc = self.editor.doc
        cr.save()
        cr.translate(ox, oy)
        cr.scale(s, s)
        cr.set_source_surface(self.editor.flatten() if self.editor.selection else doc.surface, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_GOOD)
        cr.paint()
        cr.restore()
        hadj = self.area.scroller.get_hadjustment()
        vadj = self.area.scroller.get_vadjustment()
        view = self.area.view
        x0, y0 = view.to_image(hadj.get_value(), vadj.get_value())
        x1, y1 = view.to_image(hadj.get_value() + hadj.get_page_size(),
                               vadj.get_value() + vadj.get_page_size())
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(doc.width, x1), min(doc.height, y1)
        if x1 - x0 < doc.width or y1 - y0 < doc.height:
            cr.set_source_rgb(0.9, 0.1, 0.1)
            cr.set_line_width(1)
            cr.rectangle(ox + x0 * s + 0.5, oy + y0 * s + 0.5, (x1 - x0) * s - 1, (y1 - y0) * s - 1)
            cr.stroke()

    def _jump(self, _widget, event):
        s, ox, oy = self._layout()
        x, y = (event.x - ox) / s, (event.y - oy) / s
        view = self.area.view
        for adj, v in ((self.area.scroller.get_hadjustment(), x),
                       (self.area.scroller.get_vadjustment(), y)):
            wx = view.to_widget(v, v)[0]
            adj.set_value(max(0, min(adj.get_upper() - adj.get_page_size(),
                                     wx - adj.get_page_size() / 2)))
        return True


class FullscreenView(Gtk.Window):
    def __init__(self, parent, surface):
        super().__init__(title="Full screen", transient_for=parent)
        self.surface = surface
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.KEY_PRESS_MASK)
        area = Gtk.DrawingArea()
        area.connect("draw", self._draw)
        self.add(area)
        self.connect("button-press-event", lambda *_: self.destroy())
        self.connect("key-press-event", lambda *_: self.destroy())
        self.show_all()
        self.fullscreen()

    def _draw(self, widget, cr):
        alloc = widget.get_allocation()
        cr.set_source_rgb(0, 0, 0)
        cr.paint()
        w, h = self.surface.get_width(), self.surface.get_height()
        s = min(1.0, alloc.width / w, alloc.height / h)
        cr.translate((alloc.width - w * s) / 2, (alloc.height - h * s) / 2)
        cr.scale(s, s)
        cr.set_source_surface(self.surface, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_GOOD if s < 1 else cairo.FILTER_NEAREST)
        cr.paint()
