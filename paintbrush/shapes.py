"""Geometry and rendering for the Shapes gallery.

Box shapes are described in unit coordinates and stretched to the rectangle
the user drags out.  Lines, curves and polygons carry explicit points.
"""

import math

import cairo

from . import textures
from .imageops import rgb_float

# (id, label) in gallery order
SHAPES = [
    ("line", "Line"),
    ("curve", "Curve"),
    ("oval", "Oval"),
    ("rectangle", "Rectangle"),
    ("rounded_rectangle", "Rounded rectangle"),
    ("polygon", "Polygon"),
    ("triangle", "Triangle"),
    ("right_triangle", "Right triangle"),
    ("diamond", "Diamond"),
    ("pentagon", "Pentagon"),
    ("hexagon", "Hexagon"),
    ("arrow_right", "Right arrow"),
    ("arrow_left", "Left arrow"),
    ("arrow_up", "Up arrow"),
    ("arrow_down", "Down arrow"),
    ("star4", "Four-point star"),
    ("star5", "Five-point star"),
    ("star6", "Six-point star"),
    ("callout_rect", "Rounded rectangular callout"),
    ("callout_oval", "Oval callout"),
    ("callout_cloud", "Cloud callout"),
    ("heart", "Heart"),
    ("lightning", "Lightning"),
]
SHAPE_LABELS = dict(SHAPES)

# Outline / fill styles: (id, label)
STYLES = [
    ("none", "No outline"),
    ("solid", "Solid color"),
    ("crayon", "Crayon"),
    ("marker", "Marker"),
    ("natural_pencil", "Natural pencil"),
    ("watercolor", "Watercolor"),
]
FILL_STYLES = [("none", "No fill")] + STYLES[1:]

SIZES = [1, 3, 5, 8]


def _regular(n, inner=None, rotation=-math.pi / 2):
    pts = []
    count = n * 2 if inner else n
    for i in range(count):
        r = inner if inner and i % 2 else 1.0
        a = rotation + i * 2 * math.pi / count
        pts.append((math.cos(a) * r, math.sin(a) * r))
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    return [((x - min(xs)) / w, (y - min(ys)) / h) for x, y in pts]


def _arrow(direction):
    pts = [(0, 0.25), (0.55, 0.25), (0.55, 0), (1, 0.5), (0.55, 1), (0.55, 0.75), (0, 0.75)]
    if direction == "left":
        return [(1 - x, y) for x, y in pts]
    if direction == "up":
        return [(y, 1 - x) for x, y in pts]
    if direction == "down":
        return [(y, x) for x, y in pts]
    return pts


POLYGONS = {
    "triangle": [(0.5, 0), (1, 1), (0, 1)],
    "right_triangle": [(0, 0), (1, 1), (0, 1)],
    "diamond": [(0.5, 0), (1, 0.5), (0.5, 1), (0, 0.5)],
    "pentagon": _regular(5),
    "hexagon": [(0.25, 0), (0.75, 0), (1, 0.5), (0.75, 1), (0.25, 1), (0, 0.5)],
    "arrow_right": _arrow("right"),
    "arrow_left": _arrow("left"),
    "arrow_up": _arrow("up"),
    "arrow_down": _arrow("down"),
    "star4": _regular(4, 0.38),
    "star5": _regular(5, 0.382),
    "star6": _regular(6, 0.577),
    "lightning": [(0.36, 0), (0.62, 0.27), (0.52, 0.32), (0.8, 0.56), (0.7, 0.61),
                  (1, 1), (0.42, 0.68), (0.53, 0.63), (0.2, 0.43), (0.31, 0.38), (0, 0.17)],
}

BOX_SHAPES = {k for k, _ in SHAPES} - {"line", "curve", "polygon"}


def _rounded_rect(cr, x, y, w, h, r):
    r = max(0.0, min(r, w / 2, h / 2))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def box_path(cr, kind, x, y, w, h):
    """Append the outline of a box shape filling (x, y, w, h) to cr's path."""
    if w < 0:
        x, w = x + w, -w
    if h < 0:
        y, h = y + h, -h
    w, h = max(w, 0.01), max(h, 0.01)
    if kind == "rectangle":
        cr.rectangle(x, y, w, h)
    elif kind == "rounded_rectangle":
        _rounded_rect(cr, x, y, w, h, min(w, h) / 6)
    elif kind == "oval":
        cr.save()
        cr.translate(x + w / 2, y + h / 2)
        cr.scale(w / 2, h / 2)
        cr.new_sub_path()
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.close_path()
        cr.restore()
    elif kind == "heart":
        def p(u, v):
            return x + u * w, y + v * h
        cr.move_to(*p(0.5, 0.27))
        cr.curve_to(*p(0.36, -0.04), *p(0, 0), *p(0, 0.33))
        cr.curve_to(*p(0, 0.62), *p(0.34, 0.76), *p(0.5, 1))
        cr.curve_to(*p(0.66, 0.76), *p(1, 0.62), *p(1, 0.33))
        cr.curve_to(*p(1, 0), *p(0.64, -0.04), *p(0.5, 0.27))
        cr.close_path()
    elif kind == "callout_rect":
        bh = h * 0.78
        r = min(w, bh) / 6
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + bh - r, r, 0, math.pi / 2)
        cr.line_to(x + w * 0.42, y + bh)
        cr.line_to(x + w * 0.16, y + h)
        cr.line_to(x + w * 0.24, y + bh)
        cr.arc(x + r, y + bh - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
    elif kind == "callout_oval":
        bh = h * 0.8
        cx, cy, rx, ry = x + w / 2, y + bh / 2, w / 2, bh / 2
        a0, a1 = math.radians(112), math.radians(140)
        cr.new_sub_path()
        cr.save()
        cr.translate(cx, cy)
        cr.scale(rx, ry)
        cr.arc(0, 0, 1, a1, a0 + 2 * math.pi)
        cr.restore()
        cr.line_to(x + w * 0.12, y + h)
        cr.close_path()
    elif kind == "callout_cloud":
        bh = h * 0.74
        cx, cy, rx, ry = x + w / 2, y + bh / 2, w / 2 * 0.86, bh / 2 * 0.8
        n = 11
        pts = [(cx + rx * math.cos(2 * math.pi * i / n - math.pi / 2),
                cy + ry * math.sin(2 * math.pi * i / n - math.pi / 2)) for i in range(n)]
        cr.new_sub_path()
        for i in range(n):
            (ax, ay), (bx, by) = pts[i], pts[(i + 1) % n]
            mx, my = (ax + bx) / 2, (ay + by) / 2
            rad = math.hypot(bx - ax, by - ay) / 2 * 1.12
            start = math.atan2(ay - my, ax - mx)
            end = math.atan2(by - my, bx - mx)
            if end <= start:
                end += 2 * math.pi
            # bulge outwards, overshoot slightly so bumps overlap
            cr.arc(mx, my, rad, start - 0.25, end + 0.25 if end - start < math.pi else end)
        cr.close_path()
        for u, v, s in ((0.22, 0.84, 0.065), (0.13, 0.92, 0.045), (0.07, 0.975, 0.025)):
            r = s * min(w, h * 1.3)
            cr.new_sub_path()
            cr.arc(x + u * w, y + v * h, r, 0, 2 * math.pi)
            cr.close_path()
    else:
        pts = POLYGONS.get(kind, POLYGONS["triangle"])
        for i, (u, v) in enumerate(pts):
            (cr.line_to if i else cr.move_to)(x + u * w, y + v * h)
        cr.close_path()


class Shape:
    """A shape that is still editable on the canvas."""

    def __init__(self, kind, color1, color2, width, outline="solid", fill="none"):
        self.kind = kind
        self.outline_color = color1
        self.fill_color = color2
        self.width = width
        self.outline = outline
        self.fill = fill
        self.rect = (0, 0, 0, 0)  # box shapes
        self.points = []  # line / curve / polygon
        self.closed = False

    # geometry -------------------------------------------------------------
    def bounds(self):
        if self.kind in BOX_SHAPES:
            x, y, w, h = self.rect
            return (min(x, x + w), min(y, y + h), abs(w), abs(h))
        xs = [p[0] for p in self.points] or [0]
        ys = [p[1] for p in self.points] or [0]
        return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    def set_bounds(self, rect):
        """Stretch the shape to a new bounding box (handle dragging)."""
        if self.kind in BOX_SHAPES:
            self.rect = rect
            return
        ox, oy, ow, oh = self.bounds()
        nx, ny, nw, nh = rect
        sx = nw / ow if ow else 1
        sy = nh / oh if oh else 1
        self.points = [(nx + (px - ox) * sx, ny + (py - oy) * sy) for px, py in self.points]

    def move(self, dx, dy):
        if self.kind in BOX_SHAPES:
            x, y, w, h = self.rect
            self.rect = (x + dx, y + dy, w, h)
        else:
            self.points = [(px + dx, py + dy) for px, py in self.points]

    def path(self, cr):
        cr.new_path()
        if self.kind in BOX_SHAPES:
            box_path(cr, self.kind, *self.rect)
        elif self.kind == "line":
            (x0, y0), (x1, y1) = self.points[0], self.points[-1]
            cr.move_to(x0, y0)
            cr.line_to(x1, y1)
        elif self.kind == "curve":
            p0, c1, c2, p3 = self.points
            cr.move_to(*p0)
            cr.curve_to(*c1, *c2, *p3)
        elif self.kind == "polygon":
            for i, p in enumerate(self.points):
                (cr.line_to if i else cr.move_to)(*p)
            if self.closed:
                cr.close_path()

    # rendering --------------------------------------------------------------
    def render(self, cr):
        """Draw the shape onto cr (in picture coordinates)."""
        open_path = self.kind in ("line", "curve") or (self.kind == "polygon" and not self.closed)
        if self.fill != "none" and not open_path:
            self._paint(cr, self.fill, self.fill_color, stroke=False)
        if self.outline != "none" or open_path:
            style = self.outline if self.outline != "none" else "solid"
            self._paint(cr, style, self.outline_color, stroke=True)

    def _paint(self, cr, style, color, stroke):
        cr.save()
        cr.set_antialias(cairo.ANTIALIAS_GRAY if self.width > 1 or self.kind not in
                         ("rectangle", "line", "polygon") else cairo.ANTIALIAS_NONE)
        cr.set_line_width(self.width)
        cr.set_line_join(cairo.LINE_JOIN_MITER if self.kind in ("rectangle", "diamond") else cairo.LINE_JOIN_ROUND)
        cr.set_line_cap(cairo.LINE_CAP_ROUND if self.kind in ("line", "curve") else cairo.LINE_CAP_BUTT)
        if self.width == 1 and self.kind in ("rectangle", "line", "polygon"):
            cr.translate(0.5, 0.5)  # land 1px aliased strokes on pixel centres
        r, g, b = rgb_float(color)
        if style == "solid":
            cr.set_source_rgb(r, g, b)
            self.path(cr)
            cr.stroke() if stroke else cr.fill()
        else:
            cr.push_group()
            cr.set_source_rgb(r, g, b)
            self.path(cr)
            if stroke:
                if style == "watercolor":
                    cr.set_line_width(self.width + 4)
                cr.stroke()
            else:
                cr.fill()
            layer = cr.pop_group()
            cr.set_source(layer)
            if style == "crayon":
                cr.identity_matrix()
                cr.mask(textures.crayon())
            elif style == "natural_pencil":
                cr.identity_matrix()
                cr.push_group()
                cr.set_source(layer)
                cr.mask(textures.pencil())
                cr.pop_group_to_source()
                cr.paint_with_alpha(0.75)
            elif style == "marker":
                cr.paint_with_alpha(0.55)
            elif style == "watercolor":
                cr.paint_with_alpha(0.4)
            else:
                cr.paint()
        cr.restore()


def gallery_icon(cr, kind, size, rgba=(0.18, 0.22, 0.28, 1.0)):
    """Draw a shape gallery thumbnail into (0, 0, size, size)."""
    cr.save()
    m = size * 0.16
    cr.set_source_rgba(*rgba)
    cr.set_line_width(max(1.0, size / 16))
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    if kind == "line":
        cr.move_to(m, size - m)
        cr.line_to(size - m, m)
    elif kind == "curve":
        cr.move_to(m, size - m)
        cr.curve_to(size * 0.2, size * 0.1, size * 0.7, size * 1.0, size - m, m)
    elif kind == "polygon":
        pts = [(0.15, 0.55), (0.45, 0.15), (0.85, 0.3), (0.7, 0.85), (0.3, 0.8)]
        for i, (u, v) in enumerate(pts):
            (cr.line_to if i else cr.move_to)(u * size, v * size)
        cr.close_path()
    else:
        box_path(cr, kind, m, m, size - 2 * m, size - 2 * m)
    cr.stroke()
    cr.restore()
