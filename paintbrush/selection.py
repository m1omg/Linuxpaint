"""Rectangular and free-form selections, including floating pixels."""

import cairo
import numpy as np

from . import imageops


class Selection:
    """A selected region of the picture.

    Until it is *lifted* the selection is only a marquee over the picture.
    Once moved or transformed the pixels float above the picture: the hole
    they leave behind is shown (and finally painted) in `hole_color`, and
    `content` is drawn stretched into `rect`.
    """

    def __init__(self, content, rect, mask=None, src_rect=None, hole_color=(255, 255, 255)):
        self.content = content  # ARGB surface, alpha 0 outside the mask
        self.mask = mask  # bool array matching content, or None for a full rectangle
        self.rect = tuple(rect)  # (x, y, w, h) placement in picture coordinates
        self.src_rect = tuple(src_rect) if src_rect else None
        self.src_mask = mask
        self.hole_color = hole_color
        self.lifted = src_rect is None  # pasted pixels float from the start
        self.content_changed = False  # rotated, inverted, pasted...
        self._knocked = None  # (key, source, surface) cache for transparent drawing
        self.outline = None  # free-form outline points (picture coords) for display

    # --- construction ----------------------------------------------------
    @classmethod
    def from_rect(cls, surface, rect, hole_color):
        x, y, w, h = imageops.clip_rect(rect, surface.get_width(), surface.get_height())
        if w <= 0 or h <= 0:
            return None
        content = imageops.crop_surface(surface, x, y, w, h)
        return cls(content, (x, y, w, h), None, (x, y, w, h), hole_color)

    @classmethod
    def from_polygon(cls, surface, points, hole_color):
        if len(points) < 3:
            return None
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        rect = (int(min(xs)), int(min(ys)), int(max(xs)) - int(min(xs)) + 1,
                int(max(ys)) - int(min(ys)) + 1)
        x, y, w, h = imageops.clip_rect(rect, surface.get_width(), surface.get_height())
        if w <= 0 or h <= 0:
            return None
        mask = imageops.polygon_mask(points, w, h, (x, y))
        if not mask.any():
            return None
        content = imageops.crop_surface(surface, x, y, w, h)
        imageops.apply_mask(content, mask)
        sel = cls(content, (x, y, w, h), mask, (x, y, w, h), hole_color)
        sel.outline = [(px - x, py - y) for px, py in points]
        return sel

    @classmethod
    def from_mask(cls, surface, mask, hole_color):
        """Selection covering the True pixels of a picture-sized mask."""
        ys, xs = np.nonzero(mask)
        if len(xs) == 0:
            return None
        x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
        sub = mask[y0:y1, x0:x1].copy()
        content = imageops.crop_surface(surface, x0, y0, x1 - x0, y1 - y0)
        imageops.apply_mask(content, sub)
        return cls(content, (x0, y0, x1 - x0, y1 - y0), sub, (x0, y0, x1 - x0, y1 - y0), hole_color)

    @classmethod
    def floating(cls, content, x, y):
        return cls(content, (x, y, content.get_width(), content.get_height()))

    # --- state -------------------------------------------------------------
    def lift(self, hole_color=None):
        if not self.lifted:
            self.lifted = True
            if hole_color is not None:
                self.hole_color = hole_color

    def moved(self):
        return self.src_rect is None or tuple(self.rect) != tuple(self.src_rect)

    def int_rect(self):
        x, y, w, h = self.rect
        return (int(round(x)), int(round(y)), max(1, int(round(w))), max(1, int(round(h))))

    def placed_content(self, transparent_color=None):
        """Content scaled to the current rect size, optionally knocking out
        one colour (transparent selection)."""
        x, y, w, h = self.int_rect()
        surf = self.content
        if (w, h) != (surf.get_width(), surf.get_height()):
            surf = imageops.scale_surface(surf, w, h, smooth=False)
        if transparent_color is not None:
            surf = imageops.knock_out(surf, transparent_color)
        return surf

    # --- drawing -----------------------------------------------------------
    def draw_hole(self, cr):
        if not self.lifted or self.src_rect is None:
            return
        x, y, w, h = self.src_rect
        cr.save()
        cr.set_source_rgb(*imageops.rgb_float(self.hole_color))
        if self.src_mask is None:
            cr.rectangle(x, y, w, h)
            cr.fill()
        else:
            cr.mask_surface(imageops.mask_surface(self.src_mask), x, y)
        cr.restore()

    def draw_content(self, cr, transparent_color=None, filter_=cairo.FILTER_NEAREST):
        if not self.lifted:
            return
        x, y, w, h = self.rect
        surf = self.content
        cw, ch = surf.get_width(), surf.get_height()
        if transparent_color is not None:
            key = (id(surf), tuple(transparent_color))
            if self._knocked is None or self._knocked[0] != key:
                self._knocked = (key, surf, imageops.knock_out(surf, transparent_color))
            surf = self._knocked[2]
        cr.save()
        cr.translate(round(x), round(y))
        cr.scale(max(1, round(w)) / cw, max(1, round(h)) / ch)
        cr.set_source_surface(surf, 0, 0)
        cr.get_source().set_filter(filter_)
        cr.rectangle(0, 0, cw, ch)
        cr.fill()
        cr.restore()

    def apply(self, surface, transparent_color=None):
        """Paint the hole and the floating pixels into the picture surface."""
        cr = cairo.Context(surface)
        self.draw_hole(cr)
        if self.lifted:
            content = self.placed_content(transparent_color)
            x, y, _w, _h = self.int_rect()
            cr.set_source_surface(content, x, y)
            cr.paint()
        surface.flush()

    def stamp(self, surface, transparent_color=None):
        """Leave a copy at the current position (Ctrl/Shift drag); the hole is
        painted once and forgotten."""
        self.apply(surface, transparent_color)
        self.src_rect = None
        self.src_mask = None

    # --- transforms (operate on the floating pixels) -------------------------
    def _set_content(self, content, mask, keep_center=True):
        x, y, w, h = self.rect
        cx, cy = x + w / 2, y + h / 2
        sx = w / self.content.get_width()
        sy = h / self.content.get_height()
        self.content = content
        self.mask = mask
        nw, nh = content.get_width() * sx, content.get_height() * sy
        if keep_center:
            self.rect = (round(cx - nw / 2), round(cy - nh / 2), round(nw), round(nh))
        else:
            self.rect = (x, y, round(nw), round(nh))
        self.outline = None

    def flip_horizontal(self):
        self._set_content(imageops.flip_horizontal(self.content),
                          None if self.mask is None else self.mask[:, ::-1].copy())

    def flip_vertical(self):
        self._set_content(imageops.flip_vertical(self.content),
                          None if self.mask is None else self.mask[::-1, :].copy())

    def rotate(self, degrees):
        k = {90: -1, 180: 2, 270: 1}[degrees % 360]
        x, y, w, h = self.rect
        cx, cy = x + w / 2, y + h / 2
        content = imageops.rotate(self.content, degrees)
        self.mask = None if self.mask is None else np.rot90(self.mask, k).copy()
        self.content = content
        if degrees % 180:
            w, h = h, w
        self.rect = (round(cx - w / 2), round(cy - h / 2), round(w), round(h))
        self.outline = None

    def resize(self, w, h):
        self.content = self.placed_content()
        self.content = imageops.scale_surface(self.content, w, h)
        self.mask = None
        x, y, _w, _h = self.rect
        self.rect = (x, y, self.content.get_width(), self.content.get_height())
        self.outline = None

    def skew(self, deg_x, deg_y):
        content = imageops.skew_surface(self.placed_content(), deg_x, deg_y, None)
        x, y, _w, _h = self.rect
        self.content = content
        self.mask = None
        self.rect = (x, y, content.get_width(), content.get_height())
        self.outline = None

    def invert_colors(self):
        self.content = imageops.copy_surface(self.content)
        imageops.invert_colors(self.content)
