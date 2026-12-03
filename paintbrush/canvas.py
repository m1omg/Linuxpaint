"""The scrolling picture view, its rulers and the canvas resize handles."""

import math

import cairo
from gi.repository import Gdk, GLib, Gtk

from . import theme
from .tools import Pointer

MARGIN = 5  # gap between the workspace edge and the picture
TRAILER = 40  # room after the picture for the resize handles
GRID_MIN_ZOOM = 3
CANVAS_HANDLE = 5


# --- custom cursors ---------------------------------------------------------------

def _outlined(cr, draw, width=1.2):
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    draw()
    path = cr.copy_path()
    cr.set_source_rgb(1, 1, 1)
    cr.set_line_width(width + 2)
    cr.stroke()
    cr.append_path(path)
    cr.set_source_rgb(0, 0, 0)
    cr.set_line_width(width)
    cr.stroke()


def _cursor_surface(kind):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 32, 32)
    cr = cairo.Context(surf)
    if kind == "pencil":
        def body():
            cr.move_to(2, 30)
            cr.line_to(4, 23)
            cr.line_to(21, 6)
            cr.line_to(26, 11)
            cr.line_to(9, 28)
            cr.close_path()
            cr.move_to(4, 23)
            cr.line_to(9, 28)
            cr.move_to(18, 9)
            cr.line_to(23, 14)
        _outlined(cr, body)
        return surf, (2, 29)
    if kind == "fill":
        def body():
            cr.move_to(13, 6)
            cr.line_to(24, 17)
            cr.line_to(16, 25)
            cr.line_to(5, 14)
            cr.close_path()
            cr.move_to(8, 11)
            cr.curve_to(4, 9, 3, 13, 4, 18)
            cr.line_to(4, 26)
        _outlined(cr, body)
        return surf, (4, 27)
    if kind == "picker":
        def body():
            cr.move_to(2, 30)
            cr.line_to(3, 26)
            cr.line_to(16, 13)
            cr.line_to(19, 16)
            cr.line_to(6, 29)
            cr.close_path()
            cr.move_to(14, 11)
            cr.line_to(21, 18)
            cr.move_to(18, 14)
            cr.line_to(24, 8)
            cr.arc(25.5, 6.5, 2.5, math.radians(135), math.radians(135) + 2 * math.pi)
        _outlined(cr, body)
        return surf, (2, 29)
    if kind == "magnifier":
        def body():
            cr.new_sub_path()
            cr.arc(12, 12, 8, 0, 2 * math.pi)
            cr.move_to(18, 18)
            cr.line_to(28, 28)
        _outlined(cr, body, 2)
        return surf, (12, 12)
    return None, (0, 0)


class CursorCache:
    def __init__(self, display):
        self.display = display
        self.cache = {}

    def get(self, name):
        if name not in self.cache:
            surf, (hx, hy) = _cursor_surface(name)
            if surf is not None:
                cursor = Gdk.Cursor.new_from_surface(self.display, surf, hx, hy)
            else:
                cursor = Gdk.Cursor.new_from_name(self.display, name)
                if cursor is None:
                    cursor = Gdk.Cursor.new_from_name(self.display, "default")
            self.cache[name] = cursor
        return self.cache[name]


# --- the picture view ----------------------------------------------------------------

class CanvasView(Gtk.DrawingArea):
    def __init__(self, editor, scroller):
        super().__init__()
        self.editor = editor
        self.scroller = scroller
        editor.view = self
        self.set_can_focus(True)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.SCROLL_MASK
                        | Gdk.EventMask.SMOOTH_SCROLL_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK
                        | Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.FOCUS_CHANGE_MASK)
        self.pressed = None
        self.canvas_drag = None  # (handle, w, h) while resizing the canvas
        self.canvas_drag_origin = None  # (press x, press y, start w, start h)
        self.cursors = None
        self.current_cursor = None
        self.zoom_shown = editor.zoom
        self.pending_scroll = None
        self.show_grid = False
        self.on_pointer = []  # callbacks(x or None, y) for the rulers
        editor.connect("document-changed", lambda *_: self.update_size())
        editor.connect("zoom-changed", self._on_zoom)
        self.connect("size-allocate", self._on_allocate)
        self.update_size()

    # --- coordinates ------------------------------------------------------------
    @property
    def zoom(self):
        return self.editor.zoom

    def to_widget(self, x, y):
        z = self.editor.zoom
        return MARGIN + x * z, MARGIN + y * z

    def to_image(self, wx, wy):
        z = self.editor.zoom
        return (wx - MARGIN) / z, (wy - MARGIN) / z

    def viewport_size(self):
        alloc = self.scroller.get_allocation()
        return max(1, alloc.width - 2 * MARGIN), max(1, alloc.height - 2 * MARGIN)

    def visible_origin(self):
        h = self.scroller.get_hadjustment().get_value()
        v = self.scroller.get_vadjustment().get_value()
        x, y = self.to_image(max(MARGIN, h), max(MARGIN, v))
        return max(0, int(x)), max(0, int(y))

    def picture_size_widget(self):
        doc = self.editor.doc
        z = self.editor.zoom
        return int(math.ceil(doc.width * z)), int(math.ceil(doc.height * z))

    def update_size(self):
        w, h = self.picture_size_widget()
        self.set_size_request(w + MARGIN + TRAILER, h + MARGIN + TRAILER)
        self.queue_draw()

    def invalidate_image(self, rect=None):
        if rect is None:
            self.queue_draw()
            return
        x, y, w, h = rect
        x0, y0 = self.to_widget(min(x, x + w), min(y, y + h))
        x1, y1 = self.to_widget(max(x, x + w), max(y, y + h))
        pad = 2 + int(self.editor.zoom)
        self.queue_draw_area(int(x0) - pad, int(y0) - pad, int(x1 - x0) + 2 * pad,
                             int(y1 - y0) + 2 * pad)

    # --- zoom ----------------------------------------------------------------------------
    def _on_zoom(self, _editor, ax, ay):
        old = self.zoom_shown
        new = self.editor.zoom
        self.zoom_shown = new
        hadj, vadj = self.scroller.get_hadjustment(), self.scroller.get_vadjustment()
        vw, vh = hadj.get_page_size(), vadj.get_page_size()
        if ax < 0 or ay < 0:
            # keep the centre of the view in place
            ax = (hadj.get_value() + vw / 2 - MARGIN) / old
            ay = (vadj.get_value() + vh / 2 - MARGIN) / old
            off_x, off_y = vw / 2, vh / 2
        else:
            off_x = MARGIN + ax * old - hadj.get_value()
            off_y = MARGIN + ay * old - vadj.get_value()
        self.pending_scroll = (MARGIN + ax * new - off_x, MARGIN + ay * new - off_y)
        self.update_size()
        self.queue_resize()

    def _on_allocate(self, _widget, _alloc):
        if self.pending_scroll is None:
            return
        target = self.pending_scroll
        self.pending_scroll = None

        def apply():
            for adj, value in zip((self.scroller.get_hadjustment(),
                                   self.scroller.get_vadjustment()), target):
                adj.set_value(max(adj.get_lower(), min(adj.get_upper() - adj.get_page_size(),
                                                       value)))
            return False

        GLib.idle_add(apply)

    # --- drawing -----------------------------------------------------------------------------
    def do_draw(self, cr):
        ed = self.editor
        doc = ed.doc
        z = ed.zoom
        pw, ph = doc.width * z, doc.height * z
        cr.set_source_rgba(*theme.color("workspace"))
        cr.paint()
        # soft drop shadow
        cr.set_source_rgba(*theme.color("shadow"))
        cr.rectangle(MARGIN + 2, MARGIN + 2, pw + 2, ph + 2)
        cr.fill()

        cr.save()
        cr.translate(MARGIN, MARGIN)
        cr.rectangle(0, 0, pw, ph)
        cr.clip()
        cr.scale(z, z)
        cr.set_source_surface(doc.surface, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_NEAREST if z >= 1 else cairo.FILTER_GOOD)
        cr.paint()
        sel = ed.selection
        if sel is not None:
            sel.draw_hole(cr)
            sel.draw_content(cr, ed.transparent_color())
        ed.tool.draw_preview(cr)
        cr.restore()

        if self.show_grid and z >= GRID_MIN_ZOOM:
            self._draw_grid(cr, pw, ph, z)

        ed.tool.draw_chrome(cr, self)
        if sel is not None and ed.tool_name not in ("select", "freeselect"):
            from .tools import draw_handles
            draw_handles(cr, sel.int_rect(), self)
        self._draw_canvas_handles(cr, pw, ph)

    def _draw_grid(self, cr, pw, ph, z):
        x0, y0, x1, y1 = cr.clip_extents()
        cr.save()
        cr.rectangle(MARGIN, MARGIN, pw, ph)
        cr.clip()
        cr.set_line_width(1)
        cr.set_source_rgba(0.5, 0.5, 0.5, 0.45)
        first = max(0, int((x0 - MARGIN) / z))
        last = min(self.editor.doc.width, int((x1 - MARGIN) / z) + 1)
        for i in range(first, last + 1):
            x = math.floor(MARGIN + i * z) + 0.5
            cr.move_to(x, max(MARGIN, y0))
            cr.line_to(x, min(MARGIN + ph, y1))
        first = max(0, int((y0 - MARGIN) / z))
        last = min(self.editor.doc.height, int((y1 - MARGIN) / z) + 1)
        for j in range(first, last + 1):
            y = math.floor(MARGIN + j * z) + 0.5
            cr.move_to(max(MARGIN, x0), y)
            cr.line_to(min(MARGIN + pw, x1), y)
        cr.stroke()
        cr.restore()

    def _canvas_handle_points(self, pw, ph):
        right, bottom = MARGIN + pw, MARGIN + ph
        return {"e": (right + 3, MARGIN + ph / 2), "s": (MARGIN + pw / 2, bottom + 3),
                "se": (right + 3, bottom + 3)}

    def _draw_canvas_handles(self, cr, pw, ph):
        cr.save()
        cr.set_line_width(1)
        for hx, hy in self._canvas_handle_points(pw, ph).values():
            cr.rectangle(math.floor(hx) - 2.5, math.floor(hy) - 2.5, CANVAS_HANDLE, CANVAS_HANDLE)
            cr.set_source_rgb(1, 1, 1)
            cr.fill_preserve()
            cr.set_source_rgb(0.33, 0.38, 0.45)
            cr.stroke()
        if self.canvas_drag:
            _handle, w, h = self.canvas_drag
            z = self.editor.zoom
            cr.set_dash([3, 3])
            cr.set_source_rgb(0.1, 0.1, 0.1)
            cr.rectangle(MARGIN + 0.5, MARGIN + 0.5, w * z, h * z)
            cr.stroke()
        cr.restore()

    def _hit_canvas_handle(self, wx, wy):
        pw, ph = self.picture_size_widget()
        for name, (hx, hy) in self._canvas_handle_points(pw, ph).items():
            if abs(wx - hx) <= 5 and abs(wy - hy) <= 5:
                return name
        return None

    # --- input ------------------------------------------------------------------------------
    def _pointer(self, event, button=0, double=False):
        x, y = self.to_image(event.x, event.y)
        return Pointer(x, y, event.x, event.y, button, event.state, double)

    def _set_cursor(self, name):
        if name == self.current_cursor or self.get_window() is None:
            return
        if self.cursors is None:
            self.cursors = CursorCache(self.get_display())
        self.current_cursor = name
        self.get_window().set_cursor(self.cursors.get(name))

    def do_button_press_event(self, event):
        self.grab_focus()
        ed = self.editor
        if event.type == Gdk.EventType.DOUBLE_BUTTON_PRESS:
            if ed.tool_name == "shape":
                ed.tool.press(self._pointer(event, event.button, double=True))
            return True
        if event.type != Gdk.EventType.BUTTON_PRESS:
            return True
        if event.button == 1 and self.pressed is None:
            handle = self._hit_canvas_handle(event.x, event.y)
            if handle:
                ed.commit_pending()
                self.canvas_drag = (handle, ed.doc.width, ed.doc.height)
                self.canvas_drag_origin = (event.x, event.y, ed.doc.width, ed.doc.height)
                self.pressed = 1
                return True
        if self.pressed is not None:
            return True
        if event.button in (1, 3):
            self.pressed = event.button
        ed.tool.press(self._pointer(event, event.button))
        return True

    def do_motion_notify_event(self, event):
        ed = self.editor
        p = self._pointer(event, self.pressed or 0)
        for cb in self.on_pointer:
            cb(p.x, p.y)
        if self.canvas_drag:
            handle, _w, _h = self.canvas_drag
            ox, oy, w0, h0 = self.canvas_drag_origin
            z = ed.zoom
            w = max(1, round(w0 + (event.x - ox) / z)) if "e" in handle else w0
            h = max(1, round(h0 + (event.y - oy) / z)) if "s" in handle else h0
            self.canvas_drag = (handle, w, h)
            ed.set_status(size=(w, h))
            self.queue_draw()
            return True
        inside = 0 <= p.x < ed.doc.width and 0 <= p.y < ed.doc.height
        ed.set_status(pos=(p.ix, p.iy) if inside else None)
        ed.tool.motion(p, self.pressed is not None)
        if self.pressed is None:
            handle = self._hit_canvas_handle(event.x, event.y)
            if handle:
                self._set_cursor({"e": "e-resize", "s": "s-resize", "se": "se-resize"}[handle])
            else:
                self._set_cursor(ed.tool.cursor_at(p) if inside or ed.has_pending() else "default")
        return True

    def do_button_release_event(self, event):
        ed = self.editor
        if self.pressed is None or event.button != self.pressed:
            return True
        self.pressed = None
        if self.canvas_drag:
            _handle, w, h = self.canvas_drag
            self.canvas_drag = None
            ed.set_status(size=None)
            ed.resize_canvas(w, h)
            self.queue_draw()
            return True
        ed.tool.release(self._pointer(event, event.button))
        return True

    def do_leave_notify_event(self, event):
        if self.pressed is None:
            self.editor.set_status(pos=None)
            self.editor.tool.leave()
            for cb in self.on_pointer:
                cb(None, None)
        return False

    def do_scroll_event(self, event):
        if event.state & Gdk.ModifierType.CONTROL_MASK:
            direction = 0
            if event.direction == Gdk.ScrollDirection.UP:
                direction = 1
            elif event.direction == Gdk.ScrollDirection.DOWN:
                direction = -1
            elif event.direction == Gdk.ScrollDirection.SMOOTH:
                _ok, _dx, dy = event.get_scroll_deltas()
                direction = 1 if dy < 0 else -1 if dy > 0 else 0
            if direction:
                x, y = self.to_image(event.x, event.y)
                self.editor.zoom_step(direction, (x, y))
            return True
        return False


# --- rulers ------------------------------------------------------------------------------------

class Ruler(Gtk.DrawingArea):
    SIZE = 18
    STEPS = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000]

    def __init__(self, view, horizontal):
        super().__init__()
        self.view = view
        self.horizontal = horizontal
        self.mark = None
        if horizontal:
            self.set_size_request(-1, self.SIZE)
        else:
            self.set_size_request(self.SIZE, -1)
        adj = (view.scroller.get_hadjustment() if horizontal else view.scroller.get_vadjustment())
        adj.connect("value-changed", lambda *_: self.queue_draw())
        view.editor.connect("zoom-changed", lambda *_: self.queue_draw())
        view.on_pointer.append(self._pointer)

    def _pointer(self, x, y):
        self.mark = x if self.horizontal else y
        self.queue_draw()

    def do_draw(self, cr):
        alloc = self.get_allocation()
        length = alloc.width if self.horizontal else alloc.height
        z = self.view.editor.zoom
        adj = (self.view.scroller.get_hadjustment() if self.horizontal
               else self.view.scroller.get_vadjustment())
        offset = adj.get_value()
        cr.set_source_rgba(*theme.color("ruler_bg"))
        cr.paint()
        cr.set_source_rgba(*theme.color("ruler_line"))
        cr.set_line_width(1)
        if self.horizontal:
            cr.move_to(0, self.SIZE - 0.5)
            cr.line_to(length, self.SIZE - 0.5)
        else:
            cr.move_to(self.SIZE - 0.5, 0)
            cr.line_to(self.SIZE - 0.5, length)
        cr.stroke()
        step = next((s for s in self.STEPS if s * z >= 60), self.STEPS[-1])
        minor = step / 10 if step >= 10 else step / 2 if step >= 2 else step
        first = math.floor((offset - MARGIN) / z / minor) * minor
        last = (offset + length - MARGIN) / z
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(9)
        cr.set_source_rgba(*theme.color("ruler_text"))
        v = max(0, first)
        n = 0
        while v <= last and n < 10000:
            pos = math.floor(MARGIN + v * z - offset) + 0.5
            is_major = abs(v / step - round(v / step)) < 1e-6
            tick = self.SIZE - 2 if is_major else (self.SIZE / 3 if minor * z >= 4 else 0)
            if tick:
                if self.horizontal:
                    cr.move_to(pos, self.SIZE)
                    cr.line_to(pos, self.SIZE - tick)
                else:
                    cr.move_to(self.SIZE, pos)
                    cr.line_to(self.SIZE - tick, pos)
            if is_major:
                label = "%d" % round(v)
                if self.horizontal:
                    cr.move_to(pos + 2, 9)
                    cr.show_text(label)
                else:
                    cr.save()
                    cr.move_to(9, pos + 2)
                    cr.rotate(math.pi / 2)
                    cr.show_text(label)
                    cr.restore()
            v += minor
            n += 1
        cr.stroke()
        if self.mark is not None:
            pos = math.floor(MARGIN + self.mark * z - offset) + 0.5
            cr.set_source_rgb(0.85, 0.2, 0.2)
            if self.horizontal:
                cr.move_to(pos, 0)
                cr.line_to(pos, self.SIZE)
            else:
                cr.move_to(0, pos)
                cr.line_to(self.SIZE, pos)
            cr.stroke()


class CanvasArea(Gtk.Grid):
    """Scrolled picture view with optional rulers."""

    def __init__(self, editor):
        super().__init__()
        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_hexpand(True)
        self.scroller.set_vexpand(True)
        self.view = CanvasView(editor, self.scroller)
        self.scroller.add(self.view)
        viewport = self.scroller.get_child()
        viewport.set_shadow_type(Gtk.ShadowType.NONE)
        self.hruler = Ruler(self.view, True)
        self.vruler = Ruler(self.view, False)
        self.corner = Gtk.DrawingArea()
        self.corner.set_size_request(Ruler.SIZE, Ruler.SIZE)
        self.corner.connect("draw", self._draw_corner)
        self.attach(self.corner, 0, 0, 1, 1)
        self.attach(self.hruler, 1, 0, 1, 1)
        self.attach(self.vruler, 0, 1, 1, 1)
        self.attach(self.scroller, 1, 1, 1, 1)
        self.show_all()

    @staticmethod
    def _draw_corner(_widget, cr):
        cr.set_source_rgba(*theme.color("ruler_bg"))
        cr.paint()

    def set_rulers_visible(self, visible):
        for w in (self.hruler, self.vruler, self.corner):
            w.set_visible(visible)

    def set_grid_visible(self, visible):
        self.view.show_grid = visible
        self.view.queue_draw()
