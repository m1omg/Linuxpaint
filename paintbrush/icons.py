"""Procedurally drawn toolbar / ribbon icons for Paintbrush.

Every icon is drawn with pycairo on a 16-unit design grid (``cr.scale(size/16)``),
so the same artwork renders crisply at 16 px and 32 px and scales smoothly to
24, 48 or 128 px.  All artwork is original: simple flat shapes built from common
metaphors (scissors for cut, folder for open, magnifier for zoom, ...).

Public API
----------
``ICON_NAMES``                      tuple of every known icon name
``draw_icon(cr, name, size)``       draw into the square (0, 0)-(size, size) of ``cr``
``icon_surface(name, size, scale)`` cached ``cairo.ImageSurface`` (ARGB32, size*scale px)
``icon_pixbuf(name, size)``         cached ``GdkPixbuf.Pixbuf``
``icon_image(name, size)``          new ``Gtk.Image`` on every call

``draw_icon`` and ``icon_surface`` work headless (no display needed).
"""

from __future__ import annotations

import math
import random
from contextlib import contextmanager

import cairo
import gi

gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # noqa: E402

__all__ = ['ICON_NAMES', 'SYMBOLIC', 'draw_icon', 'icon_surface', 'icon_pixbuf', 'icon_image']

PI = math.pi
TAU = 2.0 * math.pi


# --------------------------------------------------------------------------- colours

def _hex(h: str) -> tuple[float, float, float]:
    h = h.lstrip('#')
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)


def _mix(a, b, t: float):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


OUTLINE = _hex('404850')
WHITE = _hex('ffffff')
BLACK = _hex('000000')
LIGHT = _hex('dfe6ee')
GREY_L = _hex('c5ced8')
GREY = _hex('9aa4ae')
GREY_D = _hex('6b7580')
BLUE = _hex('2b79d0')
BLUE_D = _hex('1d5aa0')
BLUE_L = _hex('8dbbec')
BLUE_XL = _hex('d5e6f8')
ORANGE = _hex('f0a030')
ORANGE_D = _hex('c97a1a')
RED = _hex('d9443a')
RED_D = _hex('a8302a')
GREEN = _hex('3a9a4a')
GREEN_L = _hex('7cc47f')
YELLOW = _hex('f5c842')
YELLOW_L = _hex('fbe38f')
PINK = _hex('f2a0b6')
PURPLE = _hex('8a5cc8')
SKY = _hex('bfe0f7')
WOOD = _hex('d9a05b')
WOOD_L = _hex('f2d3a0')
WOOD_D = _hex('9a6230')
CHECKER = _hex('c9d0d8')
LINE = _hex('a9b3bd')


def _set(cr, col, alpha: float = 1.0) -> None:
    cr.set_source_rgba(col[0], col[1], col[2], alpha)


# --------------------------------------------------------------------------- state helpers

@contextmanager
def _state(cr):
    cr.save()
    try:
        yield cr
    finally:
        cr.restore()


@contextmanager
def _group(cr, alpha: float = 1.0):
    """Draw into a temporary group and composite it with ``alpha`` on exit."""
    cr.push_group()
    ok = False
    try:
        yield cr
        ok = True
    finally:
        if ok:
            cr.pop_group_to_source()
            cr.paint_with_alpha(alpha)
        else:
            cr.pop_group()


def _reset(cr) -> None:
    cr.set_line_width(1.0)
    cr.set_line_cap(cairo.LINE_CAP_BUTT)
    cr.set_line_join(cairo.LINE_JOIN_MITER)
    cr.set_miter_limit(4.0)
    cr.set_dash([], 0.0)
    cr.set_operator(cairo.OPERATOR_OVER)
    cr.set_fill_rule(cairo.FILL_RULE_WINDING)


# --------------------------------------------------------------------------- path helpers

def _rect(cr, x0, y0, x1, y1) -> None:
    cr.rectangle(x0, y0, x1 - x0, y1 - y0)


def _rrect(cr, x, y, w, h, r) -> None:
    r = min(r, w / 2.0, h / 2.0)
    if r <= 0:
        cr.rectangle(x, y, w, h)
        return
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -PI / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, PI / 2)
    cr.arc(x + r, y + h - r, r, PI / 2, PI)
    cr.arc(x + r, y + r, r, PI, 1.5 * PI)
    cr.close_path()


def _poly(cr, pts, close: bool = True) -> None:
    cr.move_to(*pts[0])
    for p in pts[1:]:
        cr.line_to(*p)
    if close:
        cr.close_path()


def _circle(cr, x, y, r) -> None:
    cr.new_sub_path()
    cr.arc(x, y, r, 0, TAU)


def _fs(cr, fill=None, stroke=OUTLINE, lw: float = 1.0, alpha: float = 1.0) -> None:
    """Fill the current path with ``fill`` then stroke it with ``stroke``."""
    if fill is not None:
        _set(cr, fill, alpha)
        if stroke is not None:
            cr.fill_preserve()
        else:
            cr.fill()
    if stroke is not None:
        _set(cr, stroke)
        cr.set_line_width(lw)
        cr.stroke()
    elif fill is None:
        cr.new_path()


def _line(cr, x0, y0, x1, y1, col=OUTLINE, lw: float = 1.0, cap=cairo.LINE_CAP_BUTT) -> None:
    with _state(cr):
        cr.move_to(x0, y0)
        cr.line_to(x1, y1)
        cr.set_line_cap(cap)
        cr.set_line_width(lw)
        _set(cr, col)
        cr.stroke()


def _hlines(cr, x0, x1, ys, col=LINE, lw: float = 1.0) -> None:
    for y in ys:
        _line(cr, x0, y, x1, y, col, lw)


def _box(cr, x, y, w, h, col) -> None:
    """Filled, pixel-aligned rectangle (no stroke)."""
    cr.rectangle(x, y, w, h)
    _set(cr, col)
    cr.fill()


# --------------------------------------------------------------------------- building blocks

def _page(cr, x0, y0, x1, y1, fold=3.0, fill=WHITE, lines=None) -> None:
    """Sheet of paper with a folded top-right corner.

    ``lines`` is an optional ``(lx0, lx1, [y, ...])`` description of text lines."""
    if fold:
        _poly(cr, [(x0, y0), (x1 - fold, y0), (x1, y0 + fold), (x1, y1), (x0, y1)])
    else:
        _rect(cr, x0, y0, x1, y1)
    _fs(cr, fill)
    if lines:
        lx0, lx1, ys = lines
        _hlines(cr, lx0, lx1, ys)
    if fold:
        _poly(cr, [(x1 - fold, y0), (x1 - fold, y0 + fold), (x1, y0 + fold)])
        _fs(cr, LIGHT)


def _folder(cr, x0, y0, x1, y1, paper: bool = False) -> None:
    """Open folder inside the half-unit box (x0, y0)-(x1, y1)."""
    w = x1 - x0
    h = y1 - y0
    with _state(cr):
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        tab = round(w * 0.33)
        ty = y0 + max(1.0, round(h * 0.18))
        _poly(cr, [(x0, y0), (x0 + tab, y0), (x0 + tab + (ty - y0), ty),
                   (x1 - 1.5, ty), (x1 - 1.5, y1), (x0, y1)])
        _fs(cr, ORANGE)
        fy = y0 + round(h * 0.47)
        if paper:
            _rect(cr, x0 + 2, ty + 1, x1 - 3.5, y1 - 1)
            _fs(cr, WHITE)
        _poly(cr, [(x0, y1), (x0 + 2.5, fy), (x1, fy), (x1 - 1.5, y1)])
        _fs(cr, YELLOW)


def _floppy(cr, x0, y0, x1, y1) -> None:
    """Floppy disk in the half-unit box (x0, y0)-(x1, y1)."""
    w = x1 - x0
    h = y1 - y0
    _poly(cr, [(x0, y0), (x1 - 2, y0), (x1, y0 + 2), (x1, y1), (x0, y1)])
    _fs(cr, BLUE)
    # metal shutter
    sh = max(3.0, round(h * 0.31))
    sx0 = x0 + max(2.0, round(w * 0.23))
    sx1 = x1 - max(2.0, round(w * 0.23))
    _rect(cr, sx0, y0, sx1, y0 + sh)
    _fs(cr, LIGHT)
    _box(cr, sx1 - 2.5, y0 + 0.5, 1.5, sh - 1.0, BLUE_D)
    # label
    ly = y0 + max(5.0, round(h * 0.54))
    _rect(cr, x0 + 2, ly, x1 - 2, y1)
    _fs(cr, WHITE)
    n = int((y1 - ly - 1) // 2)
    _hlines(cr, x0 + 3.5, x1 - 3.5, [ly + 2 + 2 * i for i in range(n)], BLUE_L)


def _marquee(cr, x: int, y: int, w: int, h: int, col=OUTLINE, period: int = 3, on: int = 2) -> None:
    """Pixel-exact 'marching ants' rectangle; x, y, w, h are integer grid edges."""
    with _state(cr):
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        cr.rectangle(x, y, w, h)
        cr.rectangle(x + 1, y + 1, w - 2, h - 2)
        _set(cr, WHITE)
        cr.fill()
    cells = [(x + i, y) for i in range(w)]
    cells += [(x + w - 1, y + j) for j in range(1, h)]
    cells += [(x + i, y + h - 1) for i in range(w - 2, -1, -1)]
    cells += [(x, y + j) for j in range(h - 2, 0, -1)]
    for k, (cx, cy) in enumerate(cells):
        if k % period < on:
            cr.rectangle(cx, cy, 1, 1)
    _set(cr, col)
    cr.fill()


def _checker(cr, x: int, y: int, w: int, h: int, cell: float = 2.0, c1=WHITE, c2=CHECKER) -> None:
    _box(cr, x, y, w, h, c1)
    with _state(cr):
        cr.rectangle(x, y, w, h)
        cr.clip()
        ny = int(math.ceil(h / cell))
        nx = int(math.ceil(w / cell))
        for j in range(ny):
            for i in range(nx):
                if (i + j) % 2:
                    cr.rectangle(x + i * cell, y + j * cell, cell, cell)
        _set(cr, c2)
        cr.fill()


def _arrow(cr, x0, y0, x1, y1, col=BLUE, lw: float = 1.5, hl: float = 3.5, hw: float = 3.5) -> None:
    """Straight arrow from (x0, y0) with its head tip at (x1, y1)."""
    d = math.hypot(x1 - x0, y1 - y0) or 1.0
    ux, uy = (x1 - x0) / d, (y1 - y0) / d
    nx, ny = -uy, ux
    bx, by = x1 - ux * hl, y1 - uy * hl
    _line(cr, x0, y0, bx + ux * 0.5, by + uy * 0.5, col, lw)
    _poly(cr, [(x1, y1), (bx + nx * hw / 2, by + ny * hw / 2), (bx - nx * hw / 2, by - ny * hw / 2)])
    _set(cr, col)
    cr.fill()


def _arc_arrow(cr, cx, cy, r, a0, a1, col=BLUE, lw: float = 2.0, hl: float = 3.6, hw: float = 4.0) -> None:
    """Circular arc from angle a0 to a1 (radians, a1 > a0 = clockwise) with an arrow head at a1."""
    d = 1.0 if a1 > a0 else -1.0
    a_end = a1 - d * (hl * 0.4) / r
    with _state(cr):
        cr.new_path()
        if d > 0:
            cr.arc(cx, cy, r, a0, a_end)
        else:
            cr.arc_negative(cx, cy, r, a0, a_end)
        cr.set_line_width(lw)
        _set(cr, col)
        cr.stroke()
    px, py = cx + r * math.cos(a1), cy + r * math.sin(a1)
    tx, ty = -math.sin(a1) * d, math.cos(a1) * d
    nx, ny = math.cos(a1), math.sin(a1)
    tip = (px + tx * hl * 0.55, py + ty * hl * 0.55)
    bcx, bcy = px - tx * hl * 0.45, py - ty * hl * 0.45
    _poly(cr, [tip, (bcx + nx * hw / 2, bcy + ny * hw / 2), (bcx - nx * hw / 2, bcy - ny * hw / 2)])
    _set(cr, col)
    cr.fill()


@contextmanager
def _along(cr, x0, y0, x1, y1):
    """Local frame: origin at (x0, y0), +x axis pointing to (x1, y1). Yields the length."""
    with _state(cr):
        cr.translate(x0, y0)
        cr.rotate(math.atan2(y1 - y0, x1 - x0))
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        yield math.hypot(x1 - x0, y1 - y0)


def _pencil(cr, tx, ty, ex, ey, w: float = 4.0, body=YELLOW, lead=OUTLINE, lw: float = 1.0) -> None:
    """Pencil with its point at (tx, ty) and the eraser end at (ex, ey)."""
    with _along(cr, tx, ty, ex, ey) as L:
        hw = w / 2.0
        t = w * 1.05
        er = w * 0.6
        fe = w * 0.35
        # eraser
        cr.move_to(L - er, -hw)
        cr.line_to(L - 0.6, -hw)
        cr.curve_to(L, -hw, L, hw, L - 0.6, hw)
        cr.line_to(L - er, hw)
        cr.close_path()
        _fs(cr, PINK, OUTLINE, lw)
        # ferrule
        _rect(cr, L - er - fe, -hw, L - er, hw)
        _fs(cr, GREY_L, OUTLINE, lw)
        # body
        _rect(cr, t, -hw, L - er - fe, hw)
        _fs(cr, body, OUTLINE, lw)
        if w >= 3.5:
            _line(cr, t + 0.5, -hw * 0.2, L - er - fe - 0.5, -hw * 0.2, _mix(body, BLACK, 0.18), 0.6)
        # sharpened wood
        _poly(cr, [(0, 0), (t, -hw), (t, hw)])
        _fs(cr, WOOD_L, OUTLINE, lw)
        # lead
        _poly(cr, [(-0.2, 0), (t * 0.42, -hw * 0.42), (t * 0.42, hw * 0.42)])
        _set(cr, lead)
        cr.fill()


def _paintbrush(cr, tx, ty, ex, ey, w: float = 3.2, paint=BLUE, handle=RED, flat: bool = False,
                lw: float = 1.0, detail: bool = False) -> None:
    """Paint brush with its bristle tip at (tx, ty) and handle end at (ex, ey)."""
    with _along(cr, tx, ty, ex, ey) as L:
        hw = w / 2.0
        b = L * 0.33
        f = L * 0.17
        h0 = b + f
        # handle
        cr.move_to(h0, -hw * 0.78)
        cr.line_to(L - hw * 0.5, -hw * 0.5)
        cr.arc(L - hw * 0.5, 0, hw * 0.5, -PI / 2, PI / 2)
        cr.line_to(h0, hw * 0.78)
        cr.close_path()
        if detail:
            g = cairo.LinearGradient(0, -hw, 0, hw)
            g.add_color_stop_rgb(0.0, *_mix(handle, WHITE, 0.35))
            g.add_color_stop_rgb(0.45, *handle)
            g.add_color_stop_rgb(1.0, *_mix(handle, BLACK, 0.25))
            cr.set_source(g)
            cr.fill_preserve()
            _fs(cr, None, OUTLINE, lw)
        else:
            _fs(cr, handle, OUTLINE, lw)
        # ferrule
        _rect(cr, b, -hw, h0, hw)
        if detail:
            g = cairo.LinearGradient(0, -hw, 0, hw)
            g.add_color_stop_rgb(0.0, *WHITE)
            g.add_color_stop_rgb(0.5, *GREY_L)
            g.add_color_stop_rgb(1.0, *GREY)
            cr.set_source(g)
            cr.fill_preserve()
            _fs(cr, None, OUTLINE, lw)
            for k in (0.35, 0.65):
                _line(cr, b + f * k, -hw + lw / 2, b + f * k, hw - lw / 2, GREY_D, lw * 0.6)
        else:
            _fs(cr, GREY_L, OUTLINE, lw)
        # bristles
        if flat:
            _poly(cr, [(b, -hw), (b * 0.3, -hw * 1.08), (0, -hw * 0.95),
                       (0, hw * 0.95), (b * 0.3, hw * 1.08), (b, hw)])
        else:
            cr.move_to(b, -hw)
            cr.curve_to(b * 0.55, -hw * 1.2, b * 0.25, -hw * 0.55, 0, 0)
            cr.curve_to(b * 0.25, hw * 0.55, b * 0.55, hw * 1.2, b, hw)
            cr.close_path()
        _fs(cr, paint, OUTLINE, lw)
        if detail:
            # glossy streak on the wet bristles
            cr.move_to(b * 0.9, -hw * 0.55)
            cr.curve_to(b * 0.6, -hw * 0.6, b * 0.35, -hw * 0.35, b * 0.2, -hw * 0.1)
            _set(cr, WHITE, 0.55)
            cr.set_line_width(lw * 0.8)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.stroke()


def _magnifier(cr, cx, cy, r, hx, hy, lens=BLUE_XL, hlw: float = 2.4) -> None:
    ang = math.atan2(hy - cy, hx - cx)
    sx, sy = cx + (r + 0.3) * math.cos(ang), cy + (r + 0.3) * math.sin(ang)
    _line(cr, sx, sy, hx, hy, OUTLINE, hlw, cairo.LINE_CAP_ROUND)
    _circle(cr, cx, cy, r)
    _fs(cr, lens, OUTLINE, 1.2)
    with _state(cr):
        cr.new_path()
        cr.arc(cx, cy, r * 0.62, PI * 1.05, PI * 1.45)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        _set(cr, WHITE)
        cr.set_line_width(0.9)
        cr.stroke()


def _bucket(cr, cx, cy, k: float = 1.0, paint=BLUE, pour: bool = True) -> None:
    """Paint bucket tipped to the right, pouring paint. (cx, cy) ~ bucket centre."""
    with _state(cr):
        cr.translate(cx, cy)
        cr.scale(k, k)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        with _state(cr):
            cr.rotate(PI / 4)
            # handle
            cr.new_path()
            cr.arc(0, -3.4, 3.6, PI, TAU)
            cr.set_line_width(0.9 / k)
            _set(cr, OUTLINE)
            cr.stroke()
            # body
            _poly(cr, [(-4, -3.4), (4, -3.4), (3, 4), (-3, 4)])
            _fs(cr, LIGHT, OUTLINE, 1.0 / k)
            _line(cr, -3.6, -0.6, 3.6, -0.6, GREY_L, 0.8 / k)
            # opening with paint
            cr.new_path()
            with _state(cr):
                cr.translate(0, -3.4)
                cr.scale(4, 1.3)
                cr.arc(0, 0, 1, 0, TAU)
            _fs(cr, paint, OUTLINE, 1.0 / k)
        if pour:
            # rim point of the opening (rotated (4, -3.4))
            c, s = math.cos(PI / 4), math.sin(PI / 4)
            rx, ry = 4 * c + 3.4 * s, 4 * s - 3.4 * c
            cr.move_to(rx - 0.8, ry - 0.9)
            cr.curve_to(rx + 1.4, ry - 0.9, rx + 1.6, ry + 1.2, rx + 1.3, ry + 2.2)
            cr.line_to(rx + 0.2, ry + 2.2)
            cr.curve_to(rx + 0.4, ry + 1.2, rx, ry + 0.4, rx - 0.8, ry + 0.4)
            cr.close_path()
            _set(cr, paint)
            cr.fill()
            # drop
            dx, dy = rx + 0.75, ry + 4.3
            cr.move_to(dx, dy - 2.0)
            cr.curve_to(dx + 0.4, dy - 1.0, dx + 1.1, dy - 0.4, dx + 1.1, dy + 0.3)
            cr.arc(dx, dy + 0.3, 1.1, 0, PI)
            cr.curve_to(dx - 1.1, dy - 0.4, dx - 0.4, dy - 1.0, dx, dy - 2.0)
            cr.close_path()
            _fs(cr, paint, None)


def _picture(cr, x0, y0, x1, y1, flip: bool = False) -> None:
    """Little landscape picture in a frame (half-unit box)."""
    _rect(cr, x0, y0, x1, y1)
    _fs(cr, SKY, None)
    with _state(cr):
        _rect(cr, x0, y0, x1, y1)
        cr.clip()
        if flip:
            cr.translate(0, y0 + y1)
            cr.scale(1, -1)
        w, h = x1 - x0, y1 - y0
        _circle(cr, x1 - w * 0.28, y0 + h * 0.3, max(0.9, h * 0.16))
        _fs(cr, YELLOW, None)
        _poly(cr, [(x0 - 1, y1 + 1), (x0 + w * 0.35, y0 + h * 0.35), (x0 + w * 0.62, y0 + h * 0.66),
                   (x0 + w * 0.75, y0 + h * 0.52), (x1 + 1, y1 + 1)])
        _fs(cr, GREEN, None)
    _rect(cr, x0, y0, x1, y1)
    _fs(cr, None, OUTLINE)


def _text(cr, s, cx, cy, size, bold=True, italic=False, family='Sans', col=OUTLINE) -> None:
    """Toy-API text whose ink box is centred on (cx, cy)."""
    with _state(cr):
        cr.select_font_face(family,
                            cairo.FONT_SLANT_ITALIC if italic else cairo.FONT_SLANT_NORMAL,
                            cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(size)
        ext = cr.text_extents(s)
        x = cx - (ext.x_bearing + ext.width / 2.0)
        y = cy - (ext.y_bearing + ext.height / 2.0)
        cr.new_path()
        cr.move_to(x, y)
        cr.text_path(s)
        _set(cr, col)
        cr.fill()


def _letter_a(cr, col=OUTLINE, x0=3.0, x1=13.0, y0=2.0, y1=14.0, t=2.2) -> None:
    """Hand drawn capital A (crisper than toy text at 16 px)."""
    cx = (x0 + x1) / 2.0
    with _state(cr):
        cr.set_line_join(cairo.LINE_JOIN_MITER)
        _poly(cr, [(x0, y1), (cx - t * 0.55, y0), (cx + t * 0.55, y0), (x1, y1),
                   (x1 - t * 1.05, y1), (cx, y0 + t * 1.7), (x0 + t * 1.05, y1)])
        _set(cr, col)
        cr.fill()
        # cross bar
        by = y0 + (y1 - y0) * 0.64
        half = (x1 - x0) / 2.0 * (by - y0) / (y1 - y0) + 0.2
        _rect(cr, cx - half, by, cx + half, by + t * 0.75)
        _set(cr, col)
        cr.fill()


def _grain(cr, x0, y0, x1, y1, cell, keep: float, seed: int) -> None:
    """Punch random holes (operator CLEAR) into the current group -> grainy texture."""
    rng = random.Random(seed)
    with _state(cr):
        cr.set_operator(cairo.OPERATOR_DEST_OUT)
        y = y0
        while y < y1:
            x = x0
            while x < x1:
                if rng.random() > keep:
                    cr.rectangle(x, y, cell, cell)
                x += cell
            y += cell
        _set(cr, BLACK)
        cr.fill()


def _blob(cr, x, y, r, seed: int, jitter: float = 0.12, n: int = 7) -> None:
    """Smooth, slightly irregular closed blob (Catmull-Rom through jittered points)."""
    rng = random.Random(seed)
    pts = []
    for i in range(n):
        a = TAU * i / n + rng.uniform(-0.15, 0.15)
        rr = r * (1.0 + rng.uniform(-jitter, jitter))
        pts.append((x + rr * math.cos(a), y + rr * math.sin(a)))
    cr.move_to(*pts[0])
    for i in range(n):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6.0, p1[1] + (p2[1] - p0[1]) / 6.0)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6.0, p2[1] - (p3[1] - p1[1]) / 6.0)
        cr.curve_to(c1[0], c1[1], c2[0], c2[1], p2[0], p2[1])
    cr.close_path()


# --------------------------------------------------------------------------- registry

_DRAWERS: dict = {}


def _icon(*names):
    def deco(fn):
        for n in names:
            _DRAWERS[n] = fn
        return fn
    return deco


def _mirror_x(fn):
    def drawer(cr, s):
        with _state(cr):
            cr.translate(16, 0)
            cr.scale(-1, 1)
            fn(cr, s)
    return drawer


# =========================================================================== FILE / APP

@_icon('new')
def _i_new(cr, s):
    _page(cr, 3.5, 1.5, 12.5, 14.5, fold=3.0)
    # a small sparkle says "new"
    with _state(cr):
        cr.translate(12.5, 12.5)
        _poly(cr, [(0, -3), (0.8, -0.8), (3, 0), (0.8, 0.8), (0, 3), (-0.8, 0.8), (-3, 0), (-0.8, -0.8)])
        _fs(cr, YELLOW, ORANGE_D, 0.8)


@_icon('open')
def _i_open(cr, s):
    _folder(cr, 1.5, 2.5, 15.0, 13.5, paper=True)


@_icon('save')
def _i_save(cr, s):
    _floppy(cr, 1.5, 1.5, 14.5, 14.5)


@_icon('save_as')
def _i_save_as(cr, s):
    _floppy(cr, 0.5, 0.5, 11.5, 11.5)
    _pencil(cr, 7.0, 15.0, 15.2, 6.8, w=3.4)


@_icon('print')
def _i_print(cr, s):
    _rect(cr, 4.5, 1.5, 11.5, 6.5)
    _fs(cr, WHITE)
    _rrect(cr, 1.5, 5.5, 13, 6, 1.0)
    _fs(cr, GREY_L)
    _box(cr, 3, 9, 10, 1, OUTLINE)
    _rect(cr, 4.5, 9.5, 11.5, 14.5)
    _fs(cr, WHITE)
    _hlines(cr, 6, 10, [11.5, 13.0], BLUE_L)
    _circle(cr, 12.5, 7.5, 0.85)
    _fs(cr, GREEN, None)


@_icon('print_preview')
def _i_print_preview(cr, s):
    _page(cr, 2.5, 1.5, 11.5, 14.5, fold=3.0, lines=(4.5, 7.5, [5.5, 7.5, 9.5]))
    _magnifier(cr, 10.2, 10.2, 3.3, 14.6, 14.6, hlw=2.0)


@_icon('page_setup')
def _i_page_setup(cr, s):
    _page(cr, 2.5, 1.5, 13.5, 14.5, fold=3.0)
    with _state(cr):
        _rect(cr, 4.5, 5.5, 11.5, 12.5)
        cr.set_dash([1.0, 1.0], 0.5)
        _fs(cr, None, BLUE)
    _hlines(cr, 6, 10, [7.5, 9.5], LINE)
    # margin arrows
    _box(cr, 3, 3, 2, 1, BLUE)
    _box(cr, 3, 3, 1, 2, BLUE)


@_icon('wallpaper')
def _i_wallpaper(cr, s):
    # stand
    _box(cr, 7, 11, 2, 3, GREY)
    _rrect(cr, 4.5, 13.5, 7, 1.5, 0.5)
    _fs(cr, GREY_L)
    # bezel
    _rrect(cr, 1.5, 2.5, 13, 9, 0.8)
    _fs(cr, _hex('56606b'))
    # screen with landscape
    with _state(cr):
        cr.rectangle(3, 4, 10, 6)
        cr.clip()
        _box(cr, 3, 4, 10, 6, SKY)
        _circle(cr, 10.5, 5.8, 1.2)
        _fs(cr, YELLOW, None)
        cr.move_to(2, 11)
        cr.curve_to(4, 6.5, 6, 6.5, 8.5, 9)
        cr.curve_to(10, 8, 12, 7.8, 14, 9.5)
        cr.line_to(14, 11)
        cr.close_path()
        _fs(cr, GREEN, None)


@_icon('properties')
def _i_properties(cr, s):
    _page(cr, 2.5, 1.5, 13.5, 14.5, fold=3.0)
    for i, y in enumerate((5, 8, 11)):
        _box(cr, 4, y - 1, 2, 2, (BLUE, GREEN, ORANGE)[i])
        _hlines(cr, 7, 11 if i else 9.5, [y - 0.5], LINE)


@_icon('about')
def _i_about(cr, s):
    _circle(cr, 8, 8, 6.5)
    _fs(cr, BLUE, BLUE_D)
    _circle(cr, 8, 4.6, 1.25)
    _fs(cr, WHITE, None)
    _rrect(cr, 7, 6.8, 2, 5.7, 0.4)
    _fs(cr, WHITE, None)


@_icon('exit')
def _i_exit(cr, s):
    # door frame (dark opening)
    _rect(cr, 2.5, 1.5, 10.5, 14.5)
    _fs(cr, _hex('56606b'))
    # open door leaf, hinged on the left
    with _state(cr):
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        _poly(cr, [(2.5, 1.5), (7.5, 3.0), (7.5, 13.0), (2.5, 14.5)])
        _fs(cr, WOOD)
    _circle(cr, 6.4, 8.3, 0.65)
    _fs(cr, OUTLINE, None)
    # exit arrow
    _poly(cr, [(8, 7), (11, 7), (11, 4.5), (15, 8), (11, 11.5), (11, 9), (8, 9)])
    _fs(cr, RED, RED_D, 0.8)


def _palette_path(cr) -> None:
    cr.move_to(1.3, 8.6)
    cr.curve_to(1.3, 4.0, 4.8, 1.3, 8.8, 1.3)
    cr.curve_to(12.7, 1.3, 15.2, 3.6, 15.2, 6.6)
    cr.curve_to(15.2, 9.0, 13.4, 9.7, 11.9, 9.9)
    cr.curve_to(10.3, 10.1, 9.9, 11.5, 10.7, 12.6)
    cr.curve_to(11.5, 13.8, 10.5, 14.9, 8.2, 14.9)
    cr.curve_to(4.0, 14.9, 1.3, 12.6, 1.3, 8.6)
    cr.close_path()
    # thumb hole
    cr.new_sub_path()
    cr.arc_negative(12.3, 6.0, 1.15, TAU, 0)
    cr.close_path()


@_icon('app')
def _i_app(cr, s):
    det = s >= 40
    lw = 1.0 if s < 40 else (0.7 if s < 96 else 0.45)
    cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
    if det:
        # soft drop shadow
        for i, a in enumerate((0.07, 0.07, 0.08)):
            with _state(cr):
                cr.translate(0.15 + 0.15 * i, 0.35 + 0.2 * i)
                _palette_path(cr)
                _set(cr, BLACK, a)
                cr.fill()
    _palette_path(cr)
    if det:
        g = cairo.LinearGradient(3, 2, 12, 15)
        g.add_color_stop_rgb(0.0, *_hex('f8ddb0'))
        g.add_color_stop_rgb(0.55, *_hex('e9b977'))
        g.add_color_stop_rgb(1.0, *_hex('d29652'))
        cr.set_source(g)
        cr.fill_preserve()
    else:
        _set(cr, _hex('eec58a'))
        cr.fill_preserve()
    _set(cr, WOOD_D)
    cr.set_line_width(lw)
    cr.stroke()
    if det:
        # subtle inner highlight along the upper-left rim
        with _state(cr):
            cr.new_path()
            cr.move_to(2.4, 8.6)
            cr.curve_to(2.4, 4.8, 5.4, 2.4, 8.8, 2.4)
            cr.set_line_width(lw * 0.9)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            _set(cr, WHITE, 0.55)
            cr.stroke()
        # wood grain
        with _state(cr):
            _palette_path(cr)
            cr.clip()
            cr.set_line_width(0.12 if s >= 96 else 0.2)
            _set(cr, WOOD_D, 0.25)
            for k in range(4):
                y = 5.5 + k * 2.6
                cr.move_to(1, y)
                cr.curve_to(5, y - 1.2, 9, y + 1.0, 16, y - 0.6)
                cr.stroke()
    dabs = [(4.6, 5.2, 1.55, RED), (8.5, 3.6, 1.45, YELLOW), (3.9, 9.4, 1.45, BLUE),
            (6.4, 12.3, 1.35, GREEN), (11.6, 3.3, 0.0, PURPLE)]
    dabs = [d for d in dabs if d[2] > 0]
    for i, (x, y, r, col) in enumerate(dabs):
        if det:
            _blob(cr, x + 0.12, y + 0.18, r, seed=i + 1)
            _set(cr, BLACK, 0.15)
            cr.fill()
            _blob(cr, x, y, r, seed=i + 1)
            g = cairo.RadialGradient(x - r * 0.4, y - r * 0.4, r * 0.1, x, y, r * 1.1)
            g.add_color_stop_rgb(0.0, *_mix(col, WHITE, 0.35))
            g.add_color_stop_rgb(1.0, *_mix(col, BLACK, 0.12))
            cr.set_source(g)
            cr.fill_preserve()
            _set(cr, _mix(col, BLACK, 0.35))
            cr.set_line_width(lw * 0.6)
            cr.stroke()
            with _state(cr):
                cr.translate(x - r * 0.38, y - r * 0.42)
                cr.scale(r * 0.38, r * 0.22)
                cr.rotate(-0.5)
                _circle(cr, 0, 0, 1)
                _set(cr, WHITE, 0.75)
                cr.fill()
        else:
            _circle(cr, x, y, r)
            _fs(cr, col, _mix(col, BLACK, 0.35), 0.8)
    # paint brush lying across the palette
    _paintbrush(cr, 6.8, 7.6, 15.4, 15.4, w=3.0 if not det else 2.7, paint=BLUE,
                handle=RED, lw=lw if det else 0.9, detail=det)


# =========================================================================== QUICK ACCESS

@_icon('undo')
def _i_undo(cr, s):
    _arc_arrow(cr, 8.8, 9.6, 4.6, PI * 0.30, -PI, BLUE, lw=2.2, hl=4.6, hw=5.2)


_DRAWERS['redo'] = _mirror_x(_i_undo)


# =========================================================================== CLIPBOARD

def _clipboard(cr) -> None:
    _rrect(cr, 1.5, 2.5, 10, 12, 1.0)
    _fs(cr, WOOD, WOOD_D)
    _rect(cr, 3.5, 4.5, 9.5, 13.5)
    _fs(cr, WOOD_L, None)
    _rrect(cr, 4.5, 1.5, 4, 3, 0.6)
    _fs(cr, GREY_L)


@_icon('paste')
def _i_paste(cr, s):
    _clipboard(cr)
    _page(cr, 6.5, 5.5, 14.5, 14.5, fold=3.0, lines=(8.5, 12.5, [9.5, 11.5]))


@_icon('paste_from')
def _i_paste_from(cr, s):
    _clipboard(cr)
    _folder(cr, 6.5, 7.5, 15.5, 14.5)


def _blade(cr, x0, y0, x1, y1, w) -> None:
    with _along(cr, x0, y0, x1, y1) as L:
        hw = w / 2.0
        cr.move_to(0, -hw)
        cr.curve_to(L * 0.5, -hw, L * 0.85, -hw * 0.4, L, 0)
        cr.curve_to(L * 0.7, hw * 0.3, L * 0.4, hw * 0.6, 0, hw)
        cr.close_path()
        _fs(cr, LIGHT, OUTLINE, 0.9)


def _ring(cr, x, y, r_out, r_in, col) -> None:
    with _state(cr):
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        _circle(cr, x, y, r_out)
        _circle(cr, x, y, r_in)
        _fs(cr, col, OUTLINE, 0.8)


@_icon('cut')
def _i_cut(cr, s):
    _ring(cr, 11.3, 12.3, 2.6, 1.3, RED)
    _blade(cr, 10.2, 10.6, 4.3, 1.2, 2.2)
    _ring(cr, 4.7, 12.3, 2.6, 1.3, RED)
    _blade(cr, 5.8, 10.6, 11.7, 1.2, 2.2)
    _circle(cr, 8, 6.8, 0.75)
    _fs(cr, GREY_D, None)


@_icon('copy')
def _i_copy(cr, s):
    _page(cr, 1.5, 1.5, 9.5, 11.5, fold=2.5, fill=BLUE_XL, lines=(3.5, 6.0, [4.5, 6.5, 8.5]))
    _page(cr, 6.5, 4.5, 14.5, 14.5, fold=2.5, lines=(8.5, 12.5, [8.5, 10.5, 12.5]))


# =========================================================================== IMAGE / SELECTION

def _cursor(cr, x, y, k=1.0) -> None:
    with _state(cr):
        cr.translate(x, y)
        cr.scale(k, k)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        _poly(cr, [(0, 0), (0, 7.2), (1.75, 5.6), (3.0, 8.2), (4.3, 7.6), (3.1, 5.0), (5.4, 5.0)])
        _fs(cr, WHITE, OUTLINE, 1.0 / k)


@_icon('select')
def _i_select(cr, s):
    _marquee(cr, 1, 2, 12, 10)
    _cursor(cr, 9.5, 7.5, 0.95)


@_icon('select_rect')
def _i_select_rect(cr, s):
    _marquee(cr, 2, 3, 12, 10)


@_icon('select_free')
def _i_select_free(cr, s):
    def path():
        cr.move_to(3.5, 6.5)
        cr.curve_to(3.0, 3.0, 7.5, 1.6, 10.5, 2.6)
        cr.curve_to(14.0, 3.8, 15.0, 8.0, 12.2, 9.4)
        cr.curve_to(10.0, 10.5, 8.6, 8.8, 7.2, 10.6)
        cr.curve_to(6.0, 12.2, 6.8, 14.3, 4.6, 14.3)
        cr.curve_to(2.4, 14.3, 3.9, 9.6, 3.5, 6.5)
        cr.close_path()
    path()
    _fs(cr, None, WHITE, 1.3)
    with _state(cr):
        path()
        cr.set_dash([2.0, 1.2], 0)
        _fs(cr, None, OUTLINE, 1.25)


@_icon('select_all')
def _i_select_all(cr, s):
    _marquee(cr, 1, 1, 14, 14)
    _rect(cr, 3.5, 3.5, 12.5, 12.5)
    _fs(cr, BLUE_L, BLUE)


@_icon('select_invert')
def _i_select_invert(cr, s):
    _marquee(cr, 1, 1, 14, 14)
    with _state(cr):
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        cr.rectangle(2, 2, 12, 12)
        cr.rectangle(5, 5, 6, 6)
        _set(cr, BLUE_L)
        cr.fill()
    _marquee(cr, 5, 5, 6, 6, period=2, on=1)


@_icon('select_delete')
def _i_select_delete(cr, s):
    _marquee(cr, 1, 1, 12, 11)
    for lw, col in ((4.2, WHITE), (2.2, RED)):
        with _state(cr):
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.move_to(9.5, 9.5)
            cr.line_to(14.2, 14.2)
            cr.move_to(14.2, 9.5)
            cr.line_to(9.5, 14.2)
            _fs(cr, None, col, lw)


@_icon('select_transparent')
def _i_select_transparent(cr, s):
    _checker(cr, 3, 3, 10, 10, 2.0)
    _circle(cr, 8, 8, 3.0)
    _fs(cr, ORANGE, ORANGE_D)
    _marquee(cr, 2, 2, 12, 12)


@_icon('crop')
def _i_crop(cr, s):
    _box(cr, 5, 5, 6, 6, BLUE_L)
    with _state(cr):
        cr.set_line_width(2.0)
        _poly(cr, [(4, 1), (4, 12), (15, 12)], close=False)
        _set(cr, OUTLINE)
        cr.stroke()
        _poly(cr, [(1, 4), (12, 4), (12, 15)], close=False)
        _set(cr, BLUE)
        cr.stroke()


@_icon('resize')
def _i_resize(cr, s):
    _rect(cr, 1.5, 1.5, 14.5, 14.5)
    with _state(cr):
        cr.set_dash([1.0, 1.0], 0.5)
        _fs(cr, WHITE, GREY_D)
    _rect(cr, 1.5, 1.5, 7.5, 7.5)
    _fs(cr, BLUE_L, OUTLINE)
    _arrow(cr, 7.0, 7.0, 13.2, 13.2, BLUE, lw=1.6, hl=4.0, hw=4.2)


def _rotate_comp(cr, kind: str) -> None:
    if kind == 'page':
        _page(cr, 1.5, 6.5, 9.5, 14.5, fold=2.0, lines=(3.5, 7.0, [9.5, 11.5]))
        _arc_arrow(cr, 8.0, 9.0, 5.5, -PI * 0.78, 0.0, BLUE, lw=2.0, hl=4.4, hw=5.0)
    elif kind == '90':
        _picture(cr, 1.5, 7.5, 9.5, 14.5)
        _arc_arrow(cr, 8.0, 9.0, 5.5, -PI * 0.78, 0.0, BLUE, lw=2.0, hl=4.4, hw=5.0)
    else:  # 180
        _picture(cr, 4.5, 8.5, 11.5, 14.5, flip=True)
        _arc_arrow(cr, 8.0, 8.5, 5.5, PI, TAU, BLUE, lw=2.0, hl=4.4, hw=5.0)


@_icon('rotate')
def _i_rotate(cr, s):
    _rotate_comp(cr, 'page')


@_icon('rotate_right')
def _i_rotate_right(cr, s):
    _rotate_comp(cr, '90')


_DRAWERS['rotate_left'] = _mirror_x(_i_rotate_right)


@_icon('rotate_180')
def _i_rotate_180(cr, s):
    _rotate_comp(cr, '180')


@_icon('flip_horizontal')
def _i_flip_horizontal(cr, s):
    with _state(cr):
        cr.set_dash([1.5, 1.0], 0)
        cr.move_to(8, 0.5)
        cr.line_to(8, 15.5)
        _fs(cr, None, GREY_D, 1.0)
    with _state(cr):
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        _poly(cr, [(1.5, 2.5), (6.5, 13.5), (1.5, 13.5)])
        _fs(cr, BLUE, OUTLINE)
        _poly(cr, [(14.5, 2.5), (9.5, 13.5), (14.5, 13.5)])
        _fs(cr, BLUE_XL, OUTLINE)


@_icon('flip_vertical')
def _i_flip_vertical(cr, s):
    with _state(cr):
        cr.transform(cairo.Matrix(0, 1, 1, 0, 0, 0))   # transpose: mirror axis becomes horizontal
        _i_flip_horizontal(cr, s)


# =========================================================================== TOOLS

@_icon('pencil')
def _i_pencil(cr, s):
    _pencil(cr, 2.0, 14.0, 14.4, 1.6, w=4.0)


@_icon('fill')
def _i_fill(cr, s):
    _bucket(cr, 6.4, 6.9, 1.12, BLUE)


@_icon('text')
def _i_text(cr, s):
    _letter_a(cr, OUTLINE, 2.5, 13.5, 2.0, 14.0, 2.4)


@_icon('eraser')
def _i_eraser(cr, s):
    _line(cr, 1.5, 14.5, 9.5, 14.5, GREY, 1.0)
    with _state(cr):
        cr.translate(8.3, 7.6)
        cr.rotate(-PI / 4)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        # side (thickness) face
        _rrect(cr, -6.2, -2.4, 12.4, 6.0, 1.0)
        _fs(cr, _mix(PINK, BLACK, 0.2), OUTLINE)
        # top face: pink rubber end + white sleeve
        _rrect(cr, -6.2, -3.6, 12.4, 6.0, 1.0)
        _fs(cr, WHITE, None)
        with _state(cr):
            cr.rectangle(-7, -4, 5.2, 8)
            cr.clip()
            _rrect(cr, -6.2, -3.6, 12.4, 6.0, 1.0)
            _fs(cr, PINK, None)
        _rrect(cr, -6.2, -3.6, 12.4, 6.0, 1.0)
        _fs(cr, None, OUTLINE)
        _line(cr, -1.8, -3.6, -1.8, 2.4, OUTLINE, 0.8)


@_icon('picker')
def _i_picker(cr, s):
    with _along(cr, 2.0, 14.0, 14.6, 1.4) as L:
        # glass tube with colour inside
        _poly(cr, [(0, 0), (2.6, -0.85), (9.0, -1.25), (9.0, 1.25), (2.6, 0.85)])
        _fs(cr, WHITE, OUTLINE, 0.9)
        _poly(cr, [(0.5, 0), (2.6, -0.45), (5.8, -0.8), (5.8, 0.8), (2.6, 0.45)])
        _fs(cr, BLUE, None)
        # collar
        _rrect(cr, 8.6, -2.2, 1.9, 4.4, 0.4)
        _fs(cr, GREY_L, OUTLINE, 0.9)
        # rubber bulb
        cr.move_to(10.5, -1.6)
        cr.line_to(L - 1.9, -1.9)
        cr.curve_to(L + 0.4, -1.9, L + 0.4, 1.9, L - 1.9, 1.9)
        cr.line_to(10.5, 1.6)
        cr.close_path()
        _fs(cr, _hex('56606b'), OUTLINE, 0.9)


@_icon('magnifier')
def _i_magnifier(cr, s):
    _magnifier(cr, 6.5, 6.5, 4.6, 14.2, 14.2, hlw=2.6)


# =========================================================================== BRUSHES

def _sample_path(cr) -> None:
    cr.move_to(1.6, 12.6)
    cr.curve_to(2.6, 9.2, 4.6, 9.6, 5.4, 11.6)
    cr.curve_to(6.2, 13.6, 8.0, 13.4, 8.8, 10.2)


_TIP = (8.8, 10.2)
_END = (15.2, 1.8)


def _std_brush(cr, paint, flat=False, handle=WOOD):
    _paintbrush(cr, _TIP[0], _TIP[1], _END[0], _END[1], w=3.0, paint=paint, handle=handle, flat=flat, lw=0.9)


@_icon('brush')
def _i_brush(cr, s):
    with _state(cr):
        _sample_path(cr)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        _fs(cr, None, BLUE, 2.2)
    _std_brush(cr, BLUE, handle=RED)


def _calligraphy(cr, s, nib_angle: float) -> None:
    nx, ny = math.cos(nib_angle) * 2.8, math.sin(nib_angle) * 2.8
    with _group(cr):
        steps = 16
        for i in range(steps + 1):
            t = i / steps - 0.5
            with _state(cr):
                cr.translate(nx * t, ny * t)
                _sample_path(cr)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                _fs(cr, None, OUTLINE, 0.45)
    _std_brush(cr, OUTLINE, flat=True, handle=BLUE)


@_icon('calligraphy1')
def _i_calligraphy1(cr, s):
    _calligraphy(cr, s, -PI / 4)


@_icon('calligraphy2')
def _i_calligraphy2(cr, s):
    _calligraphy(cr, s, PI / 4)


@_icon('airbrush')
def _i_airbrush(cr, s):
    # spray dots in a cone coming from the nozzle
    rng = random.Random(11)
    nzx, nzy = 9.0, 4.6
    _set(cr, BLUE)
    for _ in range(26):
        a = rng.uniform(-0.55, 0.55) + PI * 1.03
        d = rng.uniform(1.6, 7.6)
        x = nzx + d * math.cos(a)
        y = nzy + d * math.sin(a) + d * 0.45
        r = 0.42 + rng.random() * 0.3
        _circle(cr, x, y, r)
    cr.fill()
    # can
    _rrect(cr, 9.5, 6.5, 5, 8, 1.2)
    _fs(cr, RED, OUTLINE)
    _box(cr, 10, 9, 4, 3, WHITE)
    _hlines(cr, 10, 14, [10.5], LINE)
    _rect(cr, 10.5, 4.5, 13.5, 6.5)
    _fs(cr, GREY_L)
    _rect(cr, 9.5, 3.5, 11.5, 5.0)
    _fs(cr, GREY_D, OUTLINE, 0.8)


@_icon('oilbrush')
def _i_oilbrush(cr, s):
    with _state(cr):
        _sample_path(cr)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        _fs(cr, None, ORANGE, 3.4)
    for (dx, dy, col) in ((-0.75, -0.75, YELLOW_L), (0.0, 0.0, ORANGE_D), (0.75, 0.75, YELLOW)):
        with _state(cr):
            cr.translate(dx, dy * 0.6)
            _sample_path(cr)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            _fs(cr, None, col, 0.5)
    _std_brush(cr, ORANGE, handle=WOOD)


def _crayon(cr, tx, ty, ex, ey, w, col) -> None:
    with _along(cr, tx, ty, ex, ey) as L:
        hw = w / 2.0
        t = w * 1.0
        _poly(cr, [(0, -hw * 0.35), (t, -hw), (t, hw), (0, hw * 0.35)])
        _fs(cr, col, OUTLINE, 0.9)
        _rect(cr, t, -hw, L, hw)
        _fs(cr, col, OUTLINE, 0.9)
        _rect(cr, t + 1.0, -hw, L - 1.2, hw)
        _fs(cr, _mix(col, WHITE, 0.55), OUTLINE, 0.9)
        for k in (0.3, 0.7):
            x = t + 1.0 + (L - 2.2 - t) * k
            _line(cr, x, -hw + 0.4, x, hw - 0.4, col, 0.8)


@_icon('crayon')
def _i_crayon(cr, s):
    cell = 16.0 / max(16, s)
    with _state(cr):
        _sample_path(cr)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        _set(cr, GREEN, 0.35)
        cr.set_line_width(3.0)
        cr.stroke()
    with _group(cr):
        _sample_path(cr)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        _fs(cr, None, GREEN, 3.0)
        _grain(cr, 0, 6, 11, 16, cell, 0.7, seed=int(s) * 3 + 1)
    _crayon(cr, _TIP[0], _TIP[1], _END[0], _END[1], 3.2, GREEN)


@_icon('marker')
def _i_marker(cr, s):
    with _group(cr, 0.6):
        _sample_path(cr)
        cr.set_line_cap(cairo.LINE_CAP_BUTT)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        _fs(cr, None, YELLOW, 3.6)
    with _along(cr, _TIP[0], _TIP[1], _END[0], _END[1]) as L:
        hw = 1.9
        _poly(cr, [(0, -0.4), (0.3, -1.0), (2.0, -1.0), (2.0, 1.0), (0, 1.0)])
        _fs(cr, YELLOW, OUTLINE, 0.9)
        _rect(cr, 2.0, -1.45, 3.4, 1.45)
        _fs(cr, GREY_L, OUTLINE, 0.9)
        cr.move_to(3.4, -hw)
        cr.line_to(L - 0.8, -hw)
        cr.curve_to(L, -hw, L, hw, L - 0.8, hw)
        cr.line_to(3.4, hw)
        cr.close_path()
        _fs(cr, WHITE, OUTLINE, 0.9)
        _rect(cr, L - 3.2, -hw, L - 0.9, hw)
        _fs(cr, YELLOW, None)
        _line(cr, L - 3.2, -hw, L - 3.2, hw, OUTLINE, 0.8)


@_icon('natural_pencil')
def _i_natural_pencil(cr, s):
    cell = 16.0 / max(16, s)
    with _group(cr):
        _sample_path(cr)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        _fs(cr, None, GREY_D, 1.4)
        _grain(cr, 0, 6, 11, 16, cell, 0.7, seed=int(s) * 5 + 2)
    with _state(cr):
        _sample_path(cr)
        _set(cr, GREY_D, 0.3)
        cr.set_line_width(1.0)
        cr.stroke()
    _pencil(cr, _TIP[0], _TIP[1], _END[0], _END[1], w=3.0, body=ORANGE)


@_icon('watercolor')
def _i_watercolor(cr, s):
    for (x, y, r, col, a) in ((5.0, 11.0, 4.0, BLUE, 0.55), (8.4, 11.6, 3.0, PURPLE, 0.45),
                              (3.6, 8.6, 2.6, _hex('3ab0c8'), 0.45)):
        g = cairo.RadialGradient(x, y, 0.2, x, y, r)
        g.add_color_stop_rgba(0.0, col[0], col[1], col[2], a)
        g.add_color_stop_rgba(0.75, col[0], col[1], col[2], a * 0.75)
        g.add_color_stop_rgba(1.0, col[0], col[1], col[2], 0.0)
        cr.set_source(g)
        _blob(cr, x, y, r, seed=int(x * 10), jitter=0.1)
        cr.fill()
    _std_brush(cr, BLUE_L, handle=WOOD)


@_icon('brushes')
def _i_brushes(cr, s):
    with _state(cr):
        cr.move_to(1.4, 14.6)
        cr.curve_to(2.0, 12.8, 3.0, 12.2, 4.4, 11.6)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        _fs(cr, None, BLUE, 2.0)
    _paintbrush(cr, 4.6, 11.4, 15.0, 1.0, w=4.0, paint=BLUE, handle=RED, lw=1.0)


# =========================================================================== SHAPE OPTIONS

@_icon('outline')
def _i_outline(cr, s):
    _rect(cr, 2, 5, 11, 14)
    _fs(cr, None, BLUE, 2.0)
    _pencil(cr, 11.2, 7.6, 15.6, 0.6, w=3.0)


@_icon('shape_fill')
def _i_shape_fill(cr, s):
    _rect(cr, 6.5, 7.5, 14.5, 14.5)
    _fs(cr, BLUE, OUTLINE)
    _bucket(cr, 5.0, 5.2, 0.8, BLUE)


@_icon('size')
def _i_size(cr, s):
    y = 2
    for t in (1, 2, 3, 4):
        _box(cr, 2, y, 12, t, OUTLINE)
        y += t + 1 + (0 if t > 1 else 0)
    # (rows: 2-3, 4-6, 7-10, 11-15)


@_icon('shapes')
def _i_shapes(cr, s):
    _rect(cr, 1.5, 6.5, 8.5, 13.5)
    _fs(cr, BLUE, OUTLINE)
    with _state(cr):
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        _poly(cr, [(11.0, 7.0), (15.0, 14.5), (7.0, 14.5)])
        _fs(cr, GREEN, OUTLINE)
    _circle(cr, 10.5, 5.0, 3.6)
    _fs(cr, ORANGE, OUTLINE)


# =========================================================================== COLORS

@_icon('edit_colors')
def _i_edit_colors(cr, s):
    cx, cy, r = 8.0, 8.0, 6.6
    n = 36
    for i in range(n):
        a0 = TAU * i / n - PI / 2
        a1 = TAU * (i + 1) / n - PI / 2 + 0.02
        h = i / n
        rgb = _hsv(h, 0.85, 0.95)
        cr.move_to(cx, cy)
        cr.arc(cx, cy, r, a0, a1)
        cr.close_path()
        _set(cr, rgb)
        cr.fill()
    g = cairo.RadialGradient(cx, cy, 0, cx, cy, r)
    g.add_color_stop_rgba(0.0, 1, 1, 1, 1.0)
    g.add_color_stop_rgba(0.25, 1, 1, 1, 0.85)
    g.add_color_stop_rgba(1.0, 1, 1, 1, 0.0)
    cr.set_source(g)
    _circle(cr, cx, cy, r)
    cr.fill()
    _circle(cr, cx, cy, r)
    _fs(cr, None, OUTLINE)


def _hsv(h, s, v):
    i = int(h * 6) % 6
    f = h * 6 - int(h * 6)
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    return [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)][i]


# =========================================================================== VIEW

@_icon('zoom_in')
def _i_zoom_in(cr, s):
    _magnifier(cr, 6.5, 6.5, 5.0, 14.4, 14.4, lens=WHITE, hlw=2.6)
    _box(cr, 4, 6, 5, 1, BLUE)
    _box(cr, 6, 4, 1, 5, BLUE)


@_icon('zoom_out')
def _i_zoom_out(cr, s):
    _magnifier(cr, 6.5, 6.5, 5.0, 14.4, 14.4, lens=WHITE, hlw=2.6)
    _box(cr, 4, 6, 5, 1, BLUE)


@_icon('zoom_100')
def _i_zoom_100(cr, s):
    _magnifier(cr, 6.5, 6.5, 5.0, 14.4, 14.4, lens=WHITE, hlw=2.6)
    for x in (4, 9):
        _box(cr, x, 4, 1, 5, BLUE_D)
        _box(cr, x - 1, 5, 1, 1, BLUE_D)
    _box(cr, 6, 5, 1, 1, BLUE_D)
    _box(cr, 6, 7, 1, 1, BLUE_D)


@_icon('rulers')
def _i_rulers(cr, s):
    _poly(cr, [(1.5, 1.5), (14.5, 1.5), (14.5, 5.5), (5.5, 5.5), (5.5, 14.5), (1.5, 14.5)])
    _fs(cr, YELLOW)
    for i, v in enumerate((7.5, 9.5, 11.5, 13.5)):
        ln = 2.0 if i % 2 == 0 else 1.0
        _line(cr, v, 1.5, v, 1.5 + ln + 0.5)
        _line(cr, 1.5, v, 1.5 + ln + 0.5, v)


@_icon('gridlines')
def _i_gridlines(cr, s):
    _rect(cr, 1.5, 1.5, 14.5, 14.5)
    _fs(cr, WHITE, None)
    for v in (5.5, 10.5):
        _line(cr, v, 2, v, 14, BLUE)
        _line(cr, 2, v, 14, v, BLUE)
    _rect(cr, 1.5, 1.5, 14.5, 14.5)
    _fs(cr, None, OUTLINE)


def _window(cr, content=WHITE) -> None:
    _rect(cr, 1.5, 2.5, 14.5, 13.5)
    _fs(cr, content, None)
    _box(cr, 2, 3, 12, 2, LIGHT)
    _box(cr, 11, 3.5, 2, 1, GREY)
    _rect(cr, 1.5, 2.5, 14.5, 13.5)
    _fs(cr, None, OUTLINE)


@_icon('statusbar')
def _i_statusbar(cr, s):
    _window(cr)
    _box(cr, 2, 10, 12, 3, BLUE)
    _box(cr, 3, 11, 4, 1, WHITE)
    _box(cr, 9, 11, 1, 1, WHITE)
    _box(cr, 11, 11, 2, 1, WHITE)


@_icon('fullscreen')
def _i_fullscreen(cr, s):
    _rect(cr, 5.5, 5.5, 10.5, 10.5)
    _fs(cr, BLUE_XL, GREY)
    for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
        with _state(cr):
            cr.translate(8, 8)
            cr.scale(sx, sy)
            cr.translate(-8, -8)
            _poly(cr, [(1, 1), (6, 1), (1, 6)])
            _set(cr, BLUE)
            cr.fill()
            _line(cr, 2.5, 2.5, 5.5, 5.5, BLUE, 1.6)


@_icon('thumbnail')
def _i_thumbnail(cr, s):
    _window(cr, BLUE_XL)
    _picture(cr, 7.5, 7.5, 13.5, 12.5)


# =========================================================================== TEXT

@_icon('bold')
def _i_bold(cr, s):
    _text(cr, 'B', 8.0, 8.0, 14.5, bold=True)


@_icon('italic')
def _i_italic(cr, s):
    _text(cr, 'I', 8.0, 8.0, 14.5, bold=True, italic=True, family='Serif')


@_icon('underline')
def _i_underline(cr, s):
    _text(cr, 'U', 8.0, 6.8, 12.5, bold=True)
    _box(cr, 3, 13, 10, 1, OUTLINE)


@_icon('strikeout')
def _i_strikeout(cr, s):
    _text(cr, 'abc', 8.0, 8.5, 9.5, bold=True)
    _box(cr, 1, 8, 14, 1, RED)


@_icon('opaque')
def _i_opaque(cr, s):
    _rect(cr, 7.5, 1.5, 14.5, 8.5)
    _fs(cr, BLUE, OUTLINE)
    _rect(cr, 1.5, 3.5, 12.5, 14.5)
    _fs(cr, WHITE, OUTLINE)
    _letter_a(cr, OUTLINE, 3.5, 10.5, 5.0, 13.0, 1.6)


@_icon('transparent')
def _i_transparent(cr, s):
    _checker(cr, 2, 2, 12, 12, 2.0)
    _rect(cr, 1.5, 1.5, 14.5, 14.5)
    _fs(cr, None, GREY)
    _letter_a(cr, OUTLINE, 3.5, 12.5, 3.5, 13.0, 2.0)


# =========================================================================== MISC

@_icon('check')
def _i_check(cr, s):
    with _state(cr):
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        _poly(cr, [(3.0, 8.5), (6.5, 12.0), (13.0, 4.5)], close=False)
        _fs(cr, None, GREEN, 2.4)


@_icon('dropdown')
def _i_dropdown(cr, s):
    _poly(cr, [(4.5, 6.0), (11.5, 6.0), (8.0, 10.0)])
    _set(cr, OUTLINE)
    cr.fill()


# =========================================================================== APPEARANCE

NIGHT = _hex('34466e')


@_icon('theme_light')
def _i_theme_light(cr, s):
    with _state(cr):
        for i in range(8):
            a = i * TAU / 8
            _line(cr, 8 + 4.9 * math.cos(a), 8 + 4.9 * math.sin(a),
                  8 + 7.0 * math.cos(a), 8 + 7.0 * math.sin(a), ORANGE_D, 1.4, cairo.LINE_CAP_ROUND)
    _circle(cr, 8, 8, 3.4)
    _fs(cr, YELLOW, ORANGE_D)


def _crescent(cr, ax, ay, ar, bx, by, br) -> None:
    """Path of disc A minus disc B (B must cut A's edge in two points)."""
    dx, dy = bx - ax, by - ay
    d = math.hypot(dx, dy)
    t = math.atan2(dy, dx)
    phi = math.acos((ar * ar - br * br + d * d) / (2 * d * ar))
    p1 = (ax + ar * math.cos(t + phi), ay + ar * math.sin(t + phi))
    p2 = (ax + ar * math.cos(t - phi), ay + ar * math.sin(t - phi))
    b1 = math.atan2(p1[1] - by, p1[0] - bx)
    b2 = math.atan2(p2[1] - by, p2[0] - bx)
    cr.new_path()
    # the far side of A, from p1 round to p2 ...
    cr.arc(ax, ay, ar, t + phi, t - phi + TAU)
    # ... then back along B's edge facing A
    cr.arc_negative(bx, by, br, b2, b1)
    cr.close_path()


@_icon('theme_dark')
def _i_theme_dark(cr, s):
    with _state(cr):
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        _crescent(cr, 7.5, 8.5, 6.0, 11.6, 5.0, 5.0)
        _fs(cr, YELLOW_L, ORANGE_D)
    _poly(cr, [(13.0, 9.6), (13.5, 11.0), (14.9, 11.5), (13.5, 12.0), (13.0, 13.4),
               (12.5, 12.0), (11.1, 11.5), (12.5, 11.0)])
    _set(cr, YELLOW)
    cr.fill()


@_icon('theme_auto')
def _i_theme_auto(cr, s):
    with _state(cr):
        cr.new_path()
        cr.arc(8, 8, 6.0, PI / 2, PI * 1.5)
        cr.close_path()
        _set(cr, YELLOW)
        cr.fill()
        cr.arc(8, 8, 6.0, -PI / 2, PI / 2)
        cr.close_path()
        _set(cr, NIGHT)
        cr.fill()
        _circle(cr, 8, 8, 6.0)
        _fs(cr, None, OUTLINE)
        _line(cr, 8, 2, 8, 14, OUTLINE, 1.0)


def _draw_placeholder(cr, s=16) -> None:
    _rrect(cr, 2.5, 2.5, 11, 11, 2.0)
    _fs(cr, GREY_L, GREY)


# --------------------------------------------------------------------------- public API

ICON_NAMES: tuple[str, ...] = (
    # file / app
    'new', 'open', 'save', 'save_as', 'print', 'print_preview', 'page_setup', 'wallpaper',
    'properties', 'about', 'exit', 'app',
    # quick access
    'undo', 'redo',
    # clipboard
    'paste', 'paste_from', 'cut', 'copy',
    # image
    'select', 'select_rect', 'select_free', 'select_all', 'select_invert', 'select_delete',
    'select_transparent', 'crop', 'resize', 'rotate', 'rotate_right', 'rotate_left', 'rotate_180',
    'flip_vertical', 'flip_horizontal',
    # tools
    'pencil', 'fill', 'text', 'eraser', 'picker', 'magnifier',
    # brushes
    'brush', 'calligraphy1', 'calligraphy2', 'airbrush', 'oilbrush', 'crayon', 'marker',
    'natural_pencil', 'watercolor', 'brushes',
    # shape options
    'outline', 'shape_fill', 'size', 'shapes',
    # colours
    'edit_colors',
    # view
    'zoom_in', 'zoom_out', 'zoom_100', 'rulers', 'gridlines', 'statusbar', 'fullscreen', 'thumbnail',
    # text
    'bold', 'italic', 'underline', 'strikeout', 'opaque', 'transparent',
    # appearance
    'theme_auto', 'theme_light', 'theme_dark',
    # misc
    'check', 'dropdown',
)

# Single-colour glyphs. The ribbon paints them in the current text colour, so
# they stay readable on both light and dark backgrounds.
SYMBOLIC = frozenset({'text', 'size', 'bold', 'italic', 'underline', 'strikeout', 'dropdown'})


def draw_icon(cr, name: str, size: int) -> None:
    """Draw icon ``name`` into the square (0, 0)-(size, size) of ``cr``.

    The cairo state (matrix, source, line settings, clip, path) is left unchanged.
    Unknown names draw a neutral grey placeholder; this function never raises."""
    try:
        saved_path = cr.copy_path()
    except Exception:  # pragma: no cover - context in error state
        saved_path = None
    try:
        cr.save()
    except Exception:  # pragma: no cover
        return
    try:
        s = float(size) if isinstance(size, (int, float)) and size > 0 else 16.0
        cr.scale(s / 16.0, s / 16.0)
        cr.new_path()
        cr.rectangle(-1, -1, 18, 18)
        cr.clip()
        _reset(cr)
        fn = _DRAWERS.get(name) if isinstance(name, str) else None
        drawn = False
        if fn is not None:
            cr.push_group()
            try:
                fn(cr, s)
            except Exception:
                cr.pop_group()
            else:
                cr.pop_group_to_source()
                cr.paint()
                drawn = True
        if not drawn:
            cr.new_path()
            _reset(cr)
            _draw_placeholder(cr, s)
    except Exception:
        pass
    finally:
        try:
            cr.restore()
        except Exception:  # pragma: no cover
            pass
        try:
            cr.new_path()
            if saved_path is not None:
                cr.append_path(saved_path)
        except Exception:  # pragma: no cover
            pass


_SURFACES: dict = {}
_PIXBUFS: dict = {}


def icon_surface(name: str, size: int, scale: int = 1) -> cairo.ImageSurface:
    """Cached ARGB32 surface of ``size*scale`` pixels.

    For ``scale > 1`` the surface carries a device scale, so it paints at ``size``
    logical pixels (what ``Gtk.Image.new_from_surface`` expects on HiDPI screens)."""
    size = max(1, int(size))
    scale = max(1, int(scale))
    key = (name, size, scale)
    surf = _SURFACES.get(key)
    if surf is None:
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size * scale, size * scale)
        if scale != 1:
            surf.set_device_scale(scale, scale)
        cr = cairo.Context(surf)
        draw_icon(cr, name, size)
        del cr
        surf.flush()
        _SURFACES[key] = surf
    return surf


def _pixbuf_from_surface(surf: cairo.ImageSurface, size: int) -> GdkPixbuf.Pixbuf:
    pb = None
    try:
        pb = Gdk.pixbuf_get_from_surface(surf, 0, 0, size, size)
    except Exception:
        pb = None
    if pb is not None:
        return pb
    # Fallback: un-premultiply BGRA (little endian ARGB32) into RGBA by hand.
    surf.flush()
    w, h, stride = surf.get_width(), surf.get_height(), surf.get_stride()
    data = bytes(surf.get_data())
    out = bytearray(w * h * 4)
    for y in range(h):
        row = y * stride
        for x in range(w):
            b, g, r, a = data[row + 4 * x: row + 4 * x + 4]
            o = (y * w + x) * 4
            if a:
                out[o] = min(255, (r * 255 + a // 2) // a)
                out[o + 1] = min(255, (g * 255 + a // 2) // a)
                out[o + 2] = min(255, (b * 255 + a // 2) // a)
            out[o + 3] = a
    return GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(out)), GdkPixbuf.Colorspace.RGB,
                                           True, 8, w, h, w * 4)


def icon_pixbuf(name: str, size: int) -> GdkPixbuf.Pixbuf:
    """Cached ``GdkPixbuf.Pixbuf`` of the icon at ``size`` pixels."""
    size = max(1, int(size))
    key = (name, size)
    pb = _PIXBUFS.get(key)
    if pb is None:
        pb = _pixbuf_from_surface(icon_surface(name, size, 1), size)
        _PIXBUFS[key] = pb
    return pb


def _screen_scale() -> int:
    try:
        display = Gdk.Display.get_default()
        if display is None:
            return 1
        mon = display.get_primary_monitor() or display.get_monitor(0)
        return max(1, int(mon.get_scale_factor())) if mon is not None else 1
    except Exception:
        return 1


def icon_image(name: str, size: int) -> Gtk.Image:
    """New ``Gtk.Image`` showing the icon (HiDPI-aware)."""
    scale = _screen_scale()
    if scale > 1:
        return Gtk.Image.new_from_surface(icon_surface(name, size, scale))
    return Gtk.Image.new_from_pixbuf(icon_pixbuf(name, size))
