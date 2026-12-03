"""Drawing tools.

Every tool receives `Pointer` events in picture coordinates from the canvas
and draws its in-progress state in two layers: `draw_preview` (picture
coordinates, clipped to the picture) and `draw_chrome` (widget coordinates:
marquees, handles, the text caret).
"""

import math
import random

import cairo
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo

from . import imageops, textures
from .imageops import rgb_float
from .selection import Selection
from .shapes import BOX_SHAPES, Shape


class Pointer:
    __slots__ = ("x", "y", "wx", "wy", "button", "shift", "ctrl", "alt", "double")

    def __init__(self, x, y, wx, wy, button=0, state=0, double=False):
        self.x, self.y = x, y
        self.wx, self.wy = wx, wy
        self.button = button
        self.shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        self.ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        self.alt = bool(state & Gdk.ModifierType.MOD1_MASK)
        self.double = double

    @property
    def ix(self):
        return int(math.floor(self.x))

    @property
    def iy(self):
        return int(math.floor(self.y))


# --- selection-style handles ---------------------------------------------------

HANDLE = 7
CURSORS = {"nw": "nw-resize", "n": "n-resize", "ne": "ne-resize", "e": "e-resize",
           "se": "se-resize", "s": "s-resize", "sw": "sw-resize", "w": "w-resize",
           "move": "move", "p0": "crosshair", "p1": "crosshair"}


def handle_positions(rect, view):
    x, y, w, h = rect
    x0, y0 = view.to_widget(x, y)
    x1, y1 = view.to_widget(x + w, y + h)
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    return {"nw": (x0, y0), "n": (mx, y0), "ne": (x1, y0), "e": (x1, my),
            "se": (x1, y1), "s": (mx, y1), "sw": (x0, y1), "w": (x0, my)}


def hit_handle(rect, view, wx, wy, margin=0):
    for name, (hx, hy) in handle_positions(rect, view).items():
        if abs(wx - hx) <= HANDLE // 2 + 2 and abs(wy - hy) <= HANDLE // 2 + 2:
            return name
    x, y, w, h = rect
    x0, y0 = view.to_widget(x, y)
    x1, y1 = view.to_widget(x + w, y + h)
    if x0 - margin <= wx <= x1 + margin and y0 - margin <= wy <= y1 + margin:
        return "move"
    return None


def resize_rect(orig, handle, dx, dy, keep_aspect=False, min_size=1):
    x, y, w, h = orig
    x0, y0, x1, y1 = x, y, x + w, y + h
    if "w" in handle:
        x0 += dx
    if "e" in handle:
        x1 += dx
    if "n" in handle:
        y0 += dy
    if "s" in handle:
        y1 += dy
    if keep_aspect and w and h and len(handle) == 2:
        scale = max(abs(x1 - x0) / w, abs(y1 - y0) / h)
        nw, nh = w * scale, h * scale
        if "w" in handle:
            x0 = x1 - nw
        else:
            x1 = x0 + nw
        if "n" in handle:
            y0 = y1 - nh
        else:
            y1 = y0 + nh
    nx, nw = (x0, x1 - x0) if x1 - x0 >= min_size else (x0, min_size)
    ny, nh = (y0, y1 - y0) if y1 - y0 >= min_size else (y0, min_size)
    return (nx, ny, nw, nh)


def dashed_rect(cr, x0, y0, x1, y1):
    cr.save()
    cr.set_line_width(1)
    cr.rectangle(math.floor(x0) + 0.5, math.floor(y0) + 0.5,
                 math.floor(x1) - math.floor(x0), math.floor(y1) - math.floor(y0))
    cr.set_source_rgb(1, 1, 1)
    cr.stroke_preserve()
    cr.set_dash([4, 4])
    cr.set_source_rgb(0.15, 0.4, 0.85)
    cr.stroke()
    cr.restore()


def draw_handles(cr, rect, view, names=None):
    x, y, w, h = rect
    x0, y0 = view.to_widget(x, y)
    x1, y1 = view.to_widget(x + w, y + h)
    dashed_rect(cr, x0, y0, x1, y1)
    cr.save()
    cr.set_line_width(1)
    for name, (hx, hy) in handle_positions(rect, view).items():
        if names is not None and name not in names:
            continue
        hx, hy = math.floor(hx) - HANDLE // 2 + 0.5, math.floor(hy) - HANDLE // 2 + 0.5
        cr.rectangle(hx, hy, HANDLE - 1, HANDLE - 1)
        cr.set_source_rgb(1, 1, 1)
        cr.fill_preserve()
        cr.set_source_rgb(0.33, 0.38, 0.45)
        cr.stroke()
    cr.restore()


def draw_point_handle(cr, wx, wy):
    cr.save()
    cr.set_line_width(1)
    cr.rectangle(math.floor(wx) - HANDLE // 2 + 0.5, math.floor(wy) - HANDLE // 2 + 0.5,
                 HANDLE - 1, HANDLE - 1)
    cr.set_source_rgb(1, 1, 1)
    cr.fill_preserve()
    cr.set_source_rgb(0.33, 0.38, 0.45)
    cr.stroke()
    cr.restore()


def constrain_45(x0, y0, x1, y1):
    dx, dy = x1 - x0, y1 - y0
    angle = round(math.atan2(dy, dx) / (math.pi / 4)) * (math.pi / 4)
    length = math.hypot(dx, dy)
    if abs(math.cos(angle)) > 0.01 and abs(math.sin(angle)) > 0.01:
        length = max(abs(dx), abs(dy)) * math.sqrt(2)
    return x0 + math.cos(angle) * length, y0 + math.sin(angle) * length


def norm_rect(x0, y0, x1, y1):
    return (min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))


# --- base class ------------------------------------------------------------------

class Tool:
    cursor = "crosshair"

    def __init__(self, editor):
        self.ed = editor

    def color_for(self, button):
        return self.ed.color2 if button == 3 else self.ed.color1

    def activate(self):
        pass

    def deactivate(self):
        self.commit()

    def press(self, p):
        pass

    def motion(self, p, dragging):
        pass

    def release(self, p):
        pass

    def leave(self):
        pass

    def key_press(self, event):
        return False

    def draw_preview(self, cr):
        pass

    def draw_chrome(self, cr, view):
        pass

    def cursor_at(self, p):
        return self.cursor

    def has_pending(self):
        return False

    def commit(self):
        pass

    def cancel(self):
        pass

    def options_changed(self):
        pass


# --- pencil and eraser --------------------------------------------------------------

class PencilTool(Tool):
    cursor = "pencil"

    def __init__(self, editor):
        super().__init__(editor)
        self.last = None
        self.color = None

    def _stamp_line(self, x0, y0, x1, y1):
        surf = self.ed.doc.surface
        size = self.ed.line_width("pencil")
        surf.flush()
        arr = imageops.array_view(surf)
        h, w = arr.shape
        value = imageops.rgb_to_u32(self.color)
        off = (size - 1) // 2
        for px, py in imageops.bresenham(x0, y0, x1, y1):
            ax, ay = max(0, px - off), max(0, py - off)
            bx, by = min(w, px - off + size), min(h, py - off + size)
            if ax < bx and ay < by:
                arr[ay:by, ax:bx] = value
        surf.mark_dirty()
        pad = size + 1
        self.ed.changed((min(x0, x1) - pad, min(y0, y1) - pad,
                         abs(x1 - x0) + 2 * pad, abs(y1 - y0) + 2 * pad))

    def press(self, p):
        if p.button not in (1, 3):
            return
        self.ed.doc.push_undo()
        self.color = self.color_for(p.button)
        self.last = (p.ix, p.iy)
        self._stamp_line(p.ix, p.iy, p.ix, p.iy)

    def motion(self, p, dragging):
        if dragging and self.last:
            self._stamp_line(*self.last, p.ix, p.iy)
            self.last = (p.ix, p.iy)

    def release(self, p):
        self.last = None


class EraserTool(Tool):
    cursor = "none"

    def __init__(self, editor):
        super().__init__(editor)
        self.last = None
        self.button = 0
        self.hover = None

    def _rect_at(self, x, y):
        s = self.ed.line_width("eraser")
        return (x - s // 2, y - s // 2, s, s)

    def _erase(self, x0, y0, x1, y1):
        surf = self.ed.doc.surface
        s = self.ed.line_width("eraser")
        changed = False
        if self.button == 3:
            for px, py in imageops.bresenham(x0, y0, x1, y1):
                changed |= imageops.replace_color(surf, self._rect_at(px, py),
                                                  self.ed.color1, self.ed.color2)
        else:
            surf.flush()
            arr = imageops.array_view(surf)
            value = imageops.rgb_to_u32(self.ed.color2)
            for px, py in imageops.bresenham(x0, y0, x1, y1):
                x, y, w, h = imageops.clip_rect(self._rect_at(px, py), surf.get_width(),
                                                surf.get_height())
                if w and h:
                    arr[y:y + h, x:x + w] = value
            surf.mark_dirty()
            changed = True
        if changed:
            self.ed.changed((min(x0, x1) - s, min(y0, y1) - s, abs(x1 - x0) + 2 * s,
                             abs(y1 - y0) + 2 * s))

    def press(self, p):
        if p.button not in (1, 3):
            return
        self.button = p.button
        self.ed.doc.push_undo()
        self.last = (p.ix, p.iy)
        self._erase(p.ix, p.iy, p.ix, p.iy)

    def motion(self, p, dragging):
        old = self.hover
        self.hover = (p.ix, p.iy)
        if dragging and self.last:
            self._erase(*self.last, p.ix, p.iy)
            self.last = (p.ix, p.iy)
        for pos in (old, self.hover):
            if pos:
                self.ed.invalidate(self._rect_at(*pos))

    def release(self, p):
        self.last = None

    def leave(self):
        if self.hover:
            self.ed.invalidate(self._rect_at(*self.hover))
        self.hover = None

    def draw_chrome(self, cr, view):
        if not self.hover:
            return
        x, y, s, _ = self._rect_at(*self.hover)
        x0, y0 = view.to_widget(x, y)
        x1, y1 = view.to_widget(x + s, y + s)
        cr.save()
        cr.set_line_width(1)
        cr.rectangle(math.floor(x0) + 0.5, math.floor(y0) + 0.5,
                     max(1, math.floor(x1 - x0) - 1), max(1, math.floor(y1 - y0) - 1))
        cr.set_source_rgb(*rgb_float(self.ed.color2))
        cr.fill_preserve()
        cr.set_source_rgb(0, 0, 0)
        cr.stroke()
        cr.restore()


# --- brushes ----------------------------------------------------------------------------

class BrushTool(Tool):
    """All nine artistic brushes; `editor.brush_kind` selects the behaviour."""

    LAYER_ALPHA = {"marker": 0.6, "watercolor": 0.55}
    REDRAW_WHOLE = {"marker", "watercolor"}

    def __init__(self, editor):
        super().__init__(editor)
        self.layer = None
        self.points = []
        self.color = None
        self.kind = None
        self.width = 1
        self.timer = None
        self.travel = 0.0
        self.bristles = []
        self.rng = random.Random()

    # stroke lifecycle
    def press(self, p):
        if p.button not in (1, 3) or self.layer is not None:
            return
        doc = self.ed.doc
        self.kind = self.ed.brush_kind
        self.width = self.ed.line_width(self.kind)
        self.color = self.color_for(p.button)
        self.layer = cairo.ImageSurface(cairo.FORMAT_ARGB32, doc.width, doc.height)
        self.points = [(p.x, p.y)]
        self.travel = 0.0
        if self.kind == "oilbrush":
            n = max(3, int(self.width / 1.6))
            self.bristles = []
            for i in range(n):
                off = (i + 0.5) / n - 0.5
                shade = self.rng.uniform(-0.16, 0.12)
                self.bristles.append((off * self.width, shade, self.rng.uniform(0.55, 0.95)))
        if self.kind == "airbrush":
            self._spray()
            self.timer = GLib.timeout_add(30, self._spray_tick)
        else:
            self._segment(p.x, p.y, p.x, p.y)

    def motion(self, p, dragging):
        if not dragging or self.layer is None:
            return
        x0, y0 = self.points[-1]
        self.points.append((p.x, p.y))
        self.travel += math.hypot(p.x - x0, p.y - y0)
        if self.kind == "airbrush":
            self._spray()
        else:
            self._segment(x0, y0, p.x, p.y)

    def release(self, p):
        self.commit()

    def commit(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        if self.layer is None:
            return
        doc = self.ed.doc
        doc.push_undo()
        cr = cairo.Context(doc.surface)
        cr.set_source_surface(self.layer, 0, 0)
        cr.paint_with_alpha(self.LAYER_ALPHA.get(self.kind, 1.0))
        doc.surface.flush()
        self.layer = None
        self.points = []
        self.ed.changed()

    def cancel(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        self.layer = None
        self.points = []

    def has_pending(self):
        return self.layer is not None

    def draw_preview(self, cr):
        if self.layer is not None:
            cr.set_source_surface(self.layer, 0, 0)
            cr.paint_with_alpha(self.LAYER_ALPHA.get(self.kind, 1.0))

    # rendering helpers
    def _invalidate(self, x0, y0, x1, y1, pad):
        self.ed.invalidate((min(x0, x1) - pad, min(y0, y1) - pad,
                            abs(x1 - x0) + 2 * pad, abs(y1 - y0) + 2 * pad))

    def _segment(self, x0, y0, x1, y1):
        cr = cairo.Context(self.layer)
        r, g, b = rgb_float(self.color)
        w = self.width
        kind = self.kind
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        if kind == "brush":
            cr.set_source_rgb(r, g, b)
            cr.set_line_width(w)
            if w <= 1:
                cr.set_antialias(cairo.ANTIALIAS_NONE)
            cr.move_to(x0, y0)
            cr.line_to(x1, y1)
            cr.stroke()
        elif kind in ("calligraphy1", "calligraphy2"):
            sign = -1 if kind == "calligraphy1" else 1
            vx, vy = w / 2 * math.cos(math.pi / 4), sign * w / 2 * math.sin(math.pi / 4)
            cr.set_source_rgb(r, g, b)
            cr.move_to(x0 - vx, y0 - vy)
            cr.line_to(x0 + vx, y0 + vy)
            cr.line_to(x1 + vx, y1 + vy)
            cr.line_to(x1 - vx, y1 - vy)
            cr.close_path()
            cr.fill_preserve()
            cr.set_line_width(1)
            cr.stroke()
        elif kind == "oilbrush":
            dx, dy = x1 - x0, y1 - y0
            d = math.hypot(dx, dy) or 1.0
            nx, ny = -dy / d, dx / d
            if dx == 0 and dy == 0:
                nx, ny = 0.0, 1.0
            load = max(0.2, 1.0 - self.travel / (w * 45.0))
            bw = max(1.2, w / len(self.bristles) * 1.5)
            cr.set_line_width(bw)
            for off, shade, alpha in self.bristles:
                if shade >= 0:
                    col = tuple(c + (1 - c) * shade for c in (r, g, b))
                else:
                    col = tuple(c * (1 + shade) for c in (r, g, b))
                cr.set_source_rgba(*col, alpha * load)
                cr.move_to(x0 + nx * off, y0 + ny * off)
                cr.line_to(x1 + nx * off, y1 + ny * off)
                cr.stroke()
        elif kind in ("crayon", "natural_pencil"):
            cr.push_group()
            cr.set_source_rgb(r, g, b)
            cr.set_line_width(w)
            cr.move_to(x0, y0)
            cr.line_to(x1, y1)
            cr.stroke()
            stroke = cr.pop_group()
            cr.set_source(stroke)
            cr.mask(textures.crayon() if kind == "crayon" else textures.pencil())
        elif kind in self.REDRAW_WHOLE:
            self._redraw_whole()
            return
        self._invalidate(x0, y0, x1, y1, w + 2)

    def _redraw_whole(self):
        cr = cairo.Context(self.layer)
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        r, g, b = rgb_float(self.color)
        for i, (px, py) in enumerate(self.points):
            (cr.line_to if i else cr.move_to)(px, py)
        if len(self.points) == 1:
            cr.line_to(*self.points[0])
        path = cr.copy_path()
        w = self.width
        if self.kind == "marker":
            passes = [(w, 1.0)]
        else:  # watercolor: soft edges built from nested translucent strokes
            passes = [(w * 1.15, 0.22), (w * 0.9, 0.3), (w * 0.6, 0.4), (w * 0.3, 0.35)]
        for lw, alpha in passes:
            cr.new_path()
            cr.append_path(path)
            cr.set_line_width(lw)
            cr.set_source_rgba(r, g, b, alpha)
            cr.stroke()
        xs = [q[0] for q in self.points]
        ys = [q[1] for q in self.points]
        self._invalidate(min(xs), min(ys), max(xs), max(ys), w + 2)

    def _spray(self):
        if self.layer is None:
            return
        x, y = self.points[-1]
        radius = self.width / 2
        cr = cairo.Context(self.layer)
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        cr.set_source_rgb(*rgb_float(self.color))
        for _ in range(max(6, int(self.width * 0.9))):
            rr = radius * math.sqrt(self.rng.random())
            a = self.rng.random() * 2 * math.pi
            cr.rectangle(math.floor(x + rr * math.cos(a)), math.floor(y + rr * math.sin(a)), 1, 1)
        cr.fill()
        self._invalidate(x, y, x, y, radius + 2)

    def _spray_tick(self):
        if self.layer is None:
            self.timer = None
            return False
        self._spray()
        return True


# --- fill, picker, magnifier --------------------------------------------------------------

class FillTool(Tool):
    cursor = "fill"

    def press(self, p):
        if p.button not in (1, 3):
            return
        color = self.color_for(p.button)
        current = self.ed.pick_color(p.ix, p.iy)
        if current is None or current == color:
            return
        self.ed.doc.push_undo()
        rect = imageops.flood_fill(self.ed.doc.surface, p.ix, p.iy, color)
        self.ed.changed(rect)


class PickerTool(Tool):
    cursor = "picker"

    def press(self, p):
        if p.button not in (1, 3):
            return
        rgb = self.ed.pick_color(p.ix, p.iy)
        if rgb is not None:
            self.ed.set_color(1 if p.button == 1 else 2, rgb)
            self.ed.set_tool(self.ed.previous_tool)


class MagnifierTool(Tool):
    cursor = "magnifier"

    def __init__(self, editor):
        super().__init__(editor)
        self.hover = None

    def _next_zoom(self):
        from .editor import ZOOM_LEVELS
        bigger = [z for z in ZOOM_LEVELS if z > self.ed.zoom + 1e-9]
        return bigger[0] if bigger else None

    def _preview_rect(self):
        view = self.ed.view
        nz = self._next_zoom()
        if not (self.hover and view and nz):
            return None
        vw, vh = view.viewport_size()
        w, h = vw / nz, vh / nz
        if w >= self.ed.doc.width and h >= self.ed.doc.height:
            return None
        x, y = self.hover
        x = max(0, min(self.ed.doc.width - w, x - w / 2))
        y = max(0, min(self.ed.doc.height - h, y - h / 2))
        return (x, y, min(w, self.ed.doc.width), min(h, self.ed.doc.height))

    def motion(self, p, dragging):
        self.hover = (p.x, p.y)
        self.ed.invalidate()

    def leave(self):
        self.hover = None
        self.ed.invalidate()

    def press(self, p):
        if p.button == 1:
            self.ed.zoom_step(1, (p.x, p.y))
        elif p.button == 3:
            self.ed.zoom_step(-1, (p.x, p.y))

    def draw_chrome(self, cr, view):
        rect = self._preview_rect()
        if rect:
            x, y, w, h = rect
            x0, y0 = view.to_widget(x, y)
            x1, y1 = view.to_widget(x + w, y + h)
            cr.save()
            cr.set_line_width(1)
            cr.rectangle(math.floor(x0) + 0.5, math.floor(y0) + 0.5, math.floor(x1 - x0),
                         math.floor(y1 - y0))
            cr.set_source_rgb(0, 0, 0)
            cr.stroke()
            cr.restore()


# --- selection -------------------------------------------------------------------------------

class SelectTool(Tool):
    """Rectangular (`free=False`) or free-form selection."""

    def __init__(self, editor, free=False):
        super().__init__(editor)
        self.free = free
        self.mode = None  # None | "create" | "move" | handle name
        self.start = None
        self.points = []
        self.orig_rect = None
        self.smear = False

    def cursor_at(self, p):
        sel = self.ed.selection
        if sel and self.ed.view:
            hit = hit_handle(sel.int_rect(), self.ed.view, p.wx, p.wy)
            if hit:
                return CURSORS[hit]
        return "crosshair"

    def press(self, p):
        ed = self.ed
        sel = ed.selection
        if p.button == 3:
            if ed.context_menu_cb:
                ed.context_menu_cb(p.wx, p.wy)
            return
        if p.button != 1:
            return
        hit = hit_handle(sel.int_rect(), ed.view, p.wx, p.wy) if sel else None
        if sel and hit:
            self.mode = hit
            self.start = (p.x, p.y)
            self.orig_rect = sel.rect
            self.smear = p.shift and hit == "move"
            if self.smear:
                ed.doc.push_undo()
            elif p.ctrl and hit == "move":
                ed.lift_selection()
                if sel.moved():  # leave a copy where it is now
                    ed.doc.push_undo()
                    sel.stamp(ed.doc.surface, ed.transparent_color())
                    ed.changed()
                else:  # duplicate: the original pixels stay put
                    sel.src_rect = None
                    sel.src_mask = None
            return
        ed.commit_selection()
        self.mode = "create"
        self.start = (p.ix, p.iy)
        self.points = [(p.ix, p.iy)]
        ed.set_status(size=(0, 0))

    def motion(self, p, dragging):
        ed = self.ed
        if not dragging or self.mode is None:
            return
        if self.mode == "create":
            x = max(0, min(ed.doc.width, p.ix))
            y = max(0, min(ed.doc.height, p.iy))
            if self.free:
                if (x, y) != self.points[-1]:
                    self.points.append((x, y))
                xs = [q[0] for q in self.points]
                ys = [q[1] for q in self.points]
                ed.set_status(size=(max(xs) - min(xs), max(ys) - min(ys)))
            else:
                if p.shift:
                    side = max(abs(x - self.start[0]), abs(y - self.start[1]))
                    x = self.start[0] + (side if x >= self.start[0] else -side)
                    y = self.start[1] + (side if y >= self.start[1] else -side)
                self.points = [self.start, (x, y)]
                ed.set_status(size=(abs(x - self.start[0]), abs(y - self.start[1])))
            ed.invalidate()
            return
        sel = ed.selection
        if sel is None:
            return
        dx, dy = p.x - self.start[0], p.y - self.start[1]
        if not sel.lifted:
            if abs(dx) < 0.5 and abs(dy) < 0.5:
                return
            ed.lift_selection()
        if self.mode == "move":
            if self.smear:
                sel.stamp(ed.doc.surface, ed.transparent_color())
                ed.changed()
            x, y, w, h = self.orig_rect
            sel.rect = (round(x + dx), round(y + dy), w, h)
        else:
            sel.rect = tuple(round(v) for v in resize_rect(self.orig_rect, self.mode, dx, dy,
                                                           p.shift))
            sel.content_changed = True
            ed.set_status(size=(sel.int_rect()[2], sel.int_rect()[3]))
        ed.invalidate()

    def release(self, p):
        ed = self.ed
        mode, self.mode = self.mode, None
        if mode != "create":
            return
        surf = ed.doc.surface
        if self.free:
            sel = Selection.from_polygon(surf, self.points, ed.color2)
        else:
            (x0, y0), (x1, y1) = self.points[0], self.points[-1]
            rect = norm_rect(x0, y0, x1, y1)
            sel = Selection.from_rect(surf, rect, ed.color2) if rect[2] and rect[3] else None
        self.points = []
        ed.set_selection(sel)

    def key_press(self, event):
        sel = self.ed.selection
        if sel is None:
            return False
        step = {Gdk.KEY_Left: (-1, 0), Gdk.KEY_Right: (1, 0), Gdk.KEY_Up: (0, -1),
                Gdk.KEY_Down: (0, 1)}.get(event.keyval)
        if step:
            self.ed.lift_selection()
            x, y, w, h = sel.rect
            sel.rect = (x + step[0], y + step[1], w, h)
            self.ed.invalidate()
            return True
        if event.keyval == Gdk.KEY_Escape:
            self.ed.commit_selection()
            return True
        return False

    def draw_chrome(self, cr, view):
        if self.mode == "create" and self.points:
            if self.free:
                cr.save()
                cr.set_line_width(1)
                for i, (x, y) in enumerate(self.points):
                    wx, wy = view.to_widget(x + 0.5, y + 0.5)
                    (cr.line_to if i else cr.move_to)(math.floor(wx) + 0.5, math.floor(wy) + 0.5)
                path = cr.copy_path()
                cr.set_source_rgb(1, 1, 1)
                cr.stroke()
                cr.append_path(path)
                cr.set_dash([4, 4])
                cr.set_source_rgb(0.15, 0.4, 0.85)
                cr.stroke()
                cr.restore()
            else:
                (x0, y0), (x1, y1) = self.points[0], self.points[-1]
                rx, ry, rw, rh = norm_rect(x0, y0, x1, y1)
                a = view.to_widget(rx, ry)
                b = view.to_widget(rx + rw, ry + rh)
                dashed_rect(cr, a[0], a[1], b[0], b[1])
        sel = self.ed.selection
        if sel is not None and self.mode != "create":
            draw_handles(cr, sel.int_rect(), view)


# --- shapes --------------------------------------------------------------------------------------

class ShapeTool(Tool):
    def __init__(self, editor):
        super().__init__(editor)
        self.shape = None
        self.state = None  # "drawing" | "editing" | "curve1" | "curve2" | "polygon"
        self.drag = None  # (mode, start point, original geometry)
        self.swapped = False

    def _new_shape(self, button):
        ed = self.ed
        self.swapped = button == 3
        c1, c2 = (ed.color2, ed.color1) if self.swapped else (ed.color1, ed.color2)
        return Shape(ed.shape_kind, c1, c2, ed.line_width("shape"), ed.outline_style,
                     ed.fill_style)

    def options_changed(self):
        if self.shape is None:
            return
        ed = self.ed
        s = self.shape
        s.outline_color, s.fill_color = ((ed.color2, ed.color1) if self.swapped
                                         else (ed.color1, ed.color2))
        s.width = ed.line_width("shape")
        s.outline = ed.outline_style
        s.fill = ed.fill_style
        ed.invalidate()

    def has_pending(self):
        return self.shape is not None

    def commit(self):
        shape, self.shape = self.shape, None
        self.state = None
        self.drag = None
        if shape is None:
            return
        if shape.kind == "polygon" and len(shape.points) < 2:
            return
        doc = self.ed.doc
        doc.push_undo()
        cr = cairo.Context(doc.surface)
        cr.rectangle(0, 0, doc.width, doc.height)
        cr.clip()
        shape.render(cr)
        doc.surface.flush()
        self.ed.set_status(size=None)
        self.ed.changed()

    def cancel(self):
        self.shape = None
        self.state = None
        self.drag = None

    def _handles(self):
        s = self.shape
        if s.kind == "line":
            return {"p0": s.points[0], "p1": s.points[1]}
        return None

    def _hit(self, p):
        view = self.ed.view
        s = self.shape
        if s is None or self.state != "editing":
            return None
        pts = self._handles()
        if pts:
            for name, (x, y) in pts.items():
                wx, wy = view.to_widget(x, y)
                if abs(p.wx - wx) <= 5 and abs(p.wy - wy) <= 5:
                    return name
            x, y, w, h = s.bounds()
            return hit_handle((x, y, w, h), view, p.wx, p.wy, margin=4) and "move"
        return hit_handle(s.bounds(), view, p.wx, p.wy, margin=2)

    def cursor_at(self, p):
        hit = self._hit(p)
        return CURSORS.get(hit, "crosshair") if hit else "crosshair"

    def press(self, p):
        if p.button not in (1, 3):
            return
        ed = self.ed
        kind = ed.shape_kind
        x, y = p.x, p.y
        if self.state == "editing":
            hit = self._hit(p)
            if hit:
                s = self.shape
                self.drag = (hit, (x, y), (s.bounds(), list(s.points), s.rect))
                return
            self.commit()
        if self.state in ("curve1", "curve2"):
            self.drag = ("bend", (x, y), None)
            self._bend(x, y)
            return
        if self.state == "polygon":
            s = self.shape
            sx, sy = s.points[0]
            view = ed.view
            wx, wy = view.to_widget(sx, sy)
            if p.double or (math.hypot(p.wx - wx, p.wy - wy) < 6 and len(s.points) > 2):
                if p.double and len(s.points) > 2:
                    s.points.pop()  # the double click's first press added a point
                s.closed = True
                self.state = "editing"
                ed.invalidate()
                return
            if p.shift:
                x, y = constrain_45(*s.points[-1], x, y)
            s.points.append((x, y))
            self.drag = ("polypoint", (x, y), None)
            ed.invalidate()
            return
        s = self._new_shape(p.button)
        self.shape = s
        self.state = "drawing"
        self.drag = ("create", (x, y), None)
        if kind in BOX_SHAPES:
            s.rect = (x, y, 0, 0)
        elif kind == "curve":
            s.points = [(x, y)] * 4
        else:
            s.points = [(x, y), (x, y)]
        ed.invalidate()

    def _bend(self, x, y):
        s = self.shape
        p0, c1, c2, p3 = s.points
        if self.state == "curve1":
            s.points = [p0, (x, y), (x, y), p3]
        else:
            s.points = [p0, c1, (x, y), p3]
        self.ed.invalidate()

    def motion(self, p, dragging):
        if not dragging or self.drag is None or self.shape is None:
            return
        ed = self.ed
        s = self.shape
        mode, (sx, sy), orig = self.drag
        x, y = p.x, p.y
        if mode == "create":
            if s.kind in BOX_SHAPES:
                w, h = x - sx, y - sy
                if p.shift:
                    side = max(abs(w), abs(h))
                    w = math.copysign(side, w or 1)
                    h = math.copysign(side, h or 1)
                s.rect = (sx, sy, w, h)
            elif s.kind == "curve":
                if p.shift:
                    x, y = constrain_45(sx, sy, x, y)
                s.points = [(sx, sy), (sx, sy), (x, y), (x, y)]
            else:
                if p.shift:
                    x, y = constrain_45(sx, sy, x, y)
                s.points = [(sx, sy), (x, y)]
        elif mode == "bend":
            self._bend(x, y)
        elif mode == "polypoint":
            if p.shift:
                x, y = constrain_45(*s.points[-2], x, y)
            s.points[-1] = (x, y)
        elif mode in ("p0", "p1"):
            i = 0 if mode == "p0" else 1
            if p.shift:
                x, y = constrain_45(*s.points[1 - i], x, y)
            s.points[i] = (x, y)
        elif mode == "move":
            bounds, pts, rect = orig
            s.points = list(pts)
            s.rect = rect
            s.move(x - sx, y - sy)
        else:  # resize handle
            bounds, pts, rect = orig
            s.points = list(pts)
            s.rect = rect
            s.set_bounds(resize_rect(bounds, mode, x - sx, y - sy, p.shift))
        b = s.bounds()
        ed.set_status(size=(round(b[2]), round(b[3])))
        ed.invalidate()

    def release(self, p):
        if self.drag is None or self.shape is None:
            return
        mode = self.drag[0]
        self.drag = None
        s = self.shape
        if mode == "create":
            b = s.bounds()
            if s.kind == "curve":
                self.state = "curve1" if b[2] or b[3] else None
                if self.state is None:
                    self.shape = None
            elif s.kind == "polygon":
                if b[2] or b[3]:
                    self.state = "polygon"
                else:
                    self.shape = None
                    self.state = None
            elif b[2] < 1 and b[3] < 1:
                self.shape = None
                self.state = None
            else:
                if s.kind in BOX_SHAPES:
                    s.rect = s.bounds()
                self.state = "editing"
        elif mode == "bend":
            if self.state == "curve1":
                self.state = "curve2"
            else:
                self.commit()
        self.ed.invalidate()

    def key_press(self, event):
        if self.shape is None:
            return False
        if event.keyval == Gdk.KEY_Escape:
            self.cancel()
            self.ed.set_status(size=None)
            self.ed.invalidate()
            return True
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if self.state == "polygon":
                self.shape.closed = True
                self.state = "editing"
                self.ed.invalidate()
            else:
                self.commit()
            return True
        return False

    def draw_preview(self, cr):
        if self.shape is not None:
            self.shape.render(cr)

    def draw_chrome(self, cr, view):
        s = self.shape
        if s is None or self.state != "editing":
            return
        pts = self._handles()
        if pts:
            for x, y in pts.values():
                draw_point_handle(cr, *view.to_widget(x, y))
        else:
            draw_handles(cr, s.bounds(), view)


# --- text ------------------------------------------------------------------------------------------

PAD = 2


class TextTool(Tool):
    cursor = "text"

    def __init__(self, editor):
        super().__init__(editor)
        self.box = None  # (x, y, w, h)
        self.text = ""
        self.cursor_pos = 0
        self.anchor = 0
        self.drag = None
        self.caret_on = True
        self.blink = None
        self.im = None
        self.creating = None

    # --- formatting ----------------------------------------------------------
    def font_px(self):
        return max(1, self.ed.settings["text_point_size"]) * 96 / 72

    def _layout(self, cr):
        st = self.ed.settings
        layout = PangoCairo.create_layout(cr)
        desc = Pango.FontDescription()
        desc.set_family(st["text_typeface"])
        desc.set_absolute_size(self.font_px() * Pango.SCALE)
        desc.set_weight(Pango.Weight.BOLD if st["text_bold"] else Pango.Weight.NORMAL)
        desc.set_style(Pango.Style.ITALIC if st["text_italic"] else Pango.Style.NORMAL)
        layout.set_font_description(desc)
        attrs = Pango.AttrList()
        if st["text_underline"]:
            attrs.insert(Pango.attr_underline_new(Pango.Underline.SINGLE))
        if st["text_strikeout"]:
            attrs.insert(Pango.attr_strikethrough_new(True))
        layout.set_attributes(attrs)
        if self.box:
            layout.set_width(int(max(1, self.box[2] - 2 * PAD) * Pango.SCALE))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_text(self.text, -1)
        fo = cairo.FontOptions()
        fo.set_antialias(cairo.ANTIALIAS_GRAY)
        fo.set_hint_style(cairo.HINT_STYLE_SLIGHT)
        PangoCairo.context_set_font_options(layout.get_context(), fo)
        layout.context_changed()
        return layout

    def _measure(self):
        surf = cairo.ImageSurface(cairo.FORMAT_A8, 1, 1)
        return self._layout(cairo.Context(surf))

    def _byte(self, index):
        return len(self.text[:index].encode("utf-8"))

    def _char(self, byte_index, trailing=0):
        return len(self.text.encode("utf-8")[:byte_index].decode("utf-8", "ignore")) + trailing

    def _fit_height(self):
        layout = self._measure()
        _ink, logical = layout.get_pixel_extents()
        need = max(logical.height, self.font_px() * 1.25) + 2 * PAD
        x, y, w, h = self.box
        if need > h:
            self.box = (x, y, w, math.ceil(need))

    def options_changed(self):
        if self.box:
            self._fit_height()
            self.ed.invalidate()

    # --- lifecycle --------------------------------------------------------------
    def _open_box(self, rect):
        self.box = rect
        self.text = ""
        self.cursor_pos = self.anchor = 0
        self._fit_height()
        self._start_blink()
        self._ensure_im()
        if self.im:
            self.im.focus_in()
        self.ed.emit("text-editing-changed", True)
        self.ed.invalidate()

    def _ensure_im(self):
        view = self.ed.view
        if self.im is None and view is not None and view.get_window() is not None:
            self.im = Gtk.IMMulticontext()
            self.im.set_client_window(view.get_window())
            self.im.connect("commit", lambda _im, s: self.insert(s))

    def has_pending(self):
        return self.box is not None

    def commit(self):
        if self.box is None:
            return
        box, text = self.box, self.text
        self._close()
        if not text:
            self.ed.invalidate()
            return
        self.box = box
        self.text = text
        doc = self.ed.doc
        doc.push_undo()
        cr = cairo.Context(doc.surface)
        self._render(cr, caret=False)
        doc.surface.flush()
        self.box = None
        self.text = ""
        self.ed.changed()

    def cancel(self):
        self._close()

    def _close(self):
        self.box = None
        self.drag = None
        if self.blink:
            GLib.source_remove(self.blink)
            self.blink = None
        if self.im:
            self.im.focus_out()
            self.im.reset()
        self.ed.emit("text-editing-changed", False)

    def _start_blink(self):
        if self.blink:
            GLib.source_remove(self.blink)
        self.caret_on = True

        def tick():
            self.caret_on = not self.caret_on
            self.ed.invalidate()
            return True

        self.blink = GLib.timeout_add(530, tick)

    # --- editing ---------------------------------------------------------------------
    def _selection(self):
        return min(self.anchor, self.cursor_pos), max(self.anchor, self.cursor_pos)

    def _delete_selection(self):
        a, b = self._selection()
        if a == b:
            return False
        self.text = self.text[:a] + self.text[b:]
        self.cursor_pos = self.anchor = a
        return True

    def insert(self, s):
        if self.box is None:
            return
        self._delete_selection()
        self.text = self.text[:self.cursor_pos] + s + self.text[self.cursor_pos:]
        self.cursor_pos += len(s)
        self.anchor = self.cursor_pos
        self._changed()

    def _changed(self):
        self._fit_height()
        self.caret_on = True
        self.ed.invalidate()

    def selected_text(self):
        a, b = self._selection()
        return self.text[a:b]

    def _move_vertical(self, direction):
        layout = self._measure()
        strong, _weak = layout.get_cursor_pos(self._byte(self.cursor_pos))
        y = strong.y + (strong.height * 1.5 if direction > 0 else -strong.height * 0.5)
        if y < 0:
            return 0
        inside, index, trailing = layout.xy_to_index(strong.x, int(y))
        _w, total_h = layout.get_size()
        if y >= total_h:
            return len(self.text)
        return self._char(index, trailing)

    def key_press(self, event):
        if self.box is None:
            return False
        if self.im and self.im.filter_keypress(event):
            return True
        ctrl = event.state & Gdk.ModifierType.CONTROL_MASK
        shift = event.state & Gdk.ModifierType.SHIFT_MASK
        k = event.keyval
        st = self.ed.settings
        if ctrl:
            if k in (Gdk.KEY_a, Gdk.KEY_A):
                self.anchor, self.cursor_pos = 0, len(self.text)
            elif k in (Gdk.KEY_c, Gdk.KEY_C, Gdk.KEY_x, Gdk.KEY_X):
                if self.selected_text():
                    Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(self.selected_text(), -1)
                    if k in (Gdk.KEY_x, Gdk.KEY_X):
                        self._delete_selection()
            elif k in (Gdk.KEY_v, Gdk.KEY_V):
                text = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text()
                if text:
                    self.insert(text.replace("\r\n", "\n"))
            elif k in (Gdk.KEY_b, Gdk.KEY_B, Gdk.KEY_i, Gdk.KEY_I, Gdk.KEY_u, Gdk.KEY_U):
                key = {Gdk.KEY_b: "text_bold", Gdk.KEY_B: "text_bold", Gdk.KEY_i: "text_italic",
                       Gdk.KEY_I: "text_italic", Gdk.KEY_u: "text_underline",
                       Gdk.KEY_U: "text_underline"}[k]
                st[key] = not st[key]
                self.ed.emit("options-changed")
            elif k in (Gdk.KEY_z, Gdk.KEY_Z, Gdk.KEY_y, Gdk.KEY_Y):
                return False  # let Undo/Redo handle it
            else:
                return False
            self._changed()
            return True
        if k == Gdk.KEY_Escape:
            self.commit()
            return True
        if k in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.insert("\n")
        elif k == Gdk.KEY_BackSpace:
            if not self._delete_selection() and self.cursor_pos > 0:
                self.text = self.text[:self.cursor_pos - 1] + self.text[self.cursor_pos:]
                self.cursor_pos -= 1
                self.anchor = self.cursor_pos
        elif k in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete):
            if not self._delete_selection():
                self.text = self.text[:self.cursor_pos] + self.text[self.cursor_pos + 1:]
        elif k in (Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Home, Gdk.KEY_End, Gdk.KEY_Up,
                   Gdk.KEY_Down):
            if k == Gdk.KEY_Left:
                pos = max(0, self.cursor_pos - 1)
            elif k == Gdk.KEY_Right:
                pos = min(len(self.text), self.cursor_pos + 1)
            elif k == Gdk.KEY_Home:
                pos = self.text.rfind("\n", 0, self.cursor_pos) + 1
            elif k == Gdk.KEY_End:
                nl = self.text.find("\n", self.cursor_pos)
                pos = len(self.text) if nl < 0 else nl
            else:
                pos = self._move_vertical(1 if k == Gdk.KEY_Down else -1)
            self.cursor_pos = pos
            if not shift:
                self.anchor = pos
        elif k == Gdk.KEY_Tab:
            self.insert("\t")
        else:
            uni = Gdk.keyval_to_unicode(k)
            if uni >= 32 and not event.state & Gdk.ModifierType.MOD1_MASK:
                self.insert(chr(uni))
            else:
                return False
        self._changed()
        return True

    # --- pointer ---------------------------------------------------------------------------
    def _hit(self, p):
        if self.box is None:
            return None
        view = self.ed.view
        hit = hit_handle(self.box, view, p.wx, p.wy, margin=4)
        if hit == "move":
            x, y, w, h = self.box
            x0, y0 = view.to_widget(x, y)
            x1, y1 = view.to_widget(x + w, y + h)
            if x0 + 3 < p.wx < x1 - 3 and y0 + 3 < p.wy < y1 - 3:
                return "text"
        return hit

    def cursor_at(self, p):
        hit = self._hit(p)
        if hit == "text" or hit is None:
            return "text"
        return CURSORS[hit]

    def _index_at(self, x, y):
        bx, by, _w, _h = self.box
        layout = self._measure()
        _inside, index, trailing = layout.xy_to_index(int((x - bx - PAD) * Pango.SCALE),
                                                      int((y - by - PAD) * Pango.SCALE))
        return self._char(index, trailing)

    def press(self, p):
        if p.button != 1:
            return
        hit = self._hit(p)
        if hit == "text":
            self.cursor_pos = self._index_at(p.x, p.y)
            if not p.shift:
                self.anchor = self.cursor_pos
            self.drag = ("text", (p.x, p.y), None)
            self._changed()
            return
        if hit:
            self.drag = (hit, (p.x, p.y), self.box)
            return
        if self.box is not None:
            self.commit()
            return
        self.creating = (p.x, p.y, p.x, p.y)
        self.ed.invalidate()

    def motion(self, p, dragging):
        if not dragging:
            return
        if self.creating:
            x0, y0, _x1, _y1 = self.creating
            self.creating = (x0, y0, p.x, p.y)
            self.ed.invalidate()
            return
        if self.drag is None:
            return
        mode, (sx, sy), orig = self.drag
        if mode == "text":
            self.cursor_pos = self._index_at(p.x, p.y)
        elif mode == "move":
            x, y, w, h = orig
            self.box = (round(x + p.x - sx), round(y + p.y - sy), w, h)
        else:
            self.box = tuple(round(v) for v in resize_rect(orig, mode, p.x - sx, p.y - sy,
                                                           min_size=8))
            self._fit_height()
        self.ed.invalidate()

    def release(self, p):
        self.drag = None
        if self.creating:
            x0, y0, x1, y1 = self.creating
            self.creating = None
            rect = norm_rect(round(x0), round(y0), round(x1), round(y1))
            if rect[2] < 12 or rect[3] < 8:
                rect = (round(x0), round(y0), max(160, int(self.font_px() * 10)),
                        int(self.font_px() * 1.3 + 2 * PAD))
            self._open_box(rect)

    # --- drawing -------------------------------------------------------------------------------
    def _render(self, cr, caret):
        x, y, w, h = self.box
        cr.save()
        if self.ed.settings["text_opaque"]:
            cr.set_source_rgb(*rgb_float(self.ed.color2))
            cr.rectangle(x, y, w, h)
            cr.fill()
        cr.rectangle(x, y, w, h)
        cr.clip()
        cr.translate(x + PAD, y + PAD)
        layout = self._layout(cr)
        a, b = self._selection()
        if caret and a != b:
            # highlight the selected range
            attrs = layout.get_attributes() or Pango.AttrList()
            sel_bg = Pango.attr_background_new(0x3300, 0x7700, 0xd700)
            sel_bg.start_index, sel_bg.end_index = self._byte(a), self._byte(b)
            sel_fg = Pango.attr_foreground_new(0xffff, 0xffff, 0xffff)
            sel_fg.start_index, sel_fg.end_index = self._byte(a), self._byte(b)
            attrs.insert(sel_bg)
            attrs.insert(sel_fg)
            layout.set_attributes(attrs)
        cr.set_source_rgb(*rgb_float(self.ed.color1))
        PangoCairo.show_layout(cr, layout)
        cr.restore()
        return layout

    def draw_preview(self, cr):
        if self.box is not None:
            self._render(cr, caret=True)

    def draw_chrome(self, cr, view):
        if self.creating:
            x0, y0, x1, y1 = self.creating
            a = view.to_widget(min(x0, x1), min(y0, y1))
            b = view.to_widget(max(x0, x1), max(y0, y1))
            dashed_rect(cr, a[0], a[1], b[0], b[1])
        if self.box is None:
            return
        draw_handles(cr, self.box, view)
        if self.caret_on:
            layout = self._measure()
            strong, _weak = layout.get_cursor_pos(self._byte(self.cursor_pos))
            bx, by, _w, _h = self.box
            cx = bx + PAD + strong.x / Pango.SCALE
            cy = by + PAD + strong.y / Pango.SCALE
            ch = strong.height / Pango.SCALE
            wx, wy0 = view.to_widget(cx, cy)
            _wx, wy1 = view.to_widget(cx, cy + ch)
            cr.save()
            cr.set_line_width(1)
            cr.set_source_rgb(0, 0, 0)
            cr.move_to(math.floor(wx) + 0.5, wy0)
            cr.line_to(math.floor(wx) + 0.5, wy1)
            cr.stroke()
            cr.restore()


def create_tools(editor):
    return {
        "pencil": PencilTool(editor),
        "fill": FillTool(editor),
        "text": TextTool(editor),
        "eraser": EraserTool(editor),
        "picker": PickerTool(editor),
        "magnifier": MagnifierTool(editor),
        "brush": BrushTool(editor),
        "select": SelectTool(editor, free=False),
        "freeselect": SelectTool(editor, free=True),
        "shape": ShapeTool(editor),
    }
