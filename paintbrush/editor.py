"""Editing state shared by the canvas, the ribbon and the tools."""

import cairo
import numpy as np
from gi.repository import GObject

from . import imageops
from .document import Document
from .selection import Selection

ZOOM_LEVELS = [0.125, 0.25, 0.5, 1, 2, 3, 4, 5, 6, 7, 8]

PALETTE = [
    (0, 0, 0), (127, 127, 127), (136, 0, 21), (237, 28, 36), (255, 127, 39),
    (255, 242, 0), (34, 177, 76), (0, 162, 232), (63, 72, 204), (163, 73, 164),
    (255, 255, 255), (195, 195, 195), (185, 122, 87), (255, 174, 201), (255, 201, 14),
    (239, 228, 176), (181, 230, 29), (153, 217, 234), (112, 146, 190), (200, 191, 231),
]
CUSTOM_SLOTS = 10

# Size choices per tool (pixels)
TOOL_SIZES = {
    "pencil": [1, 2, 3, 4],
    "eraser": [4, 6, 8, 10],
    "brush": [1, 3, 5, 8],
    "calligraphy1": [4, 8, 12, 16],
    "calligraphy2": [4, 8, 12, 16],
    "airbrush": [8, 16, 24, 32],
    "oilbrush": [6, 10, 16, 24],
    "crayon": [6, 10, 16, 24],
    "marker": [6, 10, 16, 24],
    "natural_pencil": [2, 4, 6, 8],
    "watercolor": [8, 14, 20, 30],
    "shape": [1, 3, 5, 8],
}

BRUSHES = [
    ("brush", "Brush"),
    ("calligraphy1", "Calligraphy brush 1"),
    ("calligraphy2", "Calligraphy brush 2"),
    ("airbrush", "Airbrush"),
    ("oilbrush", "Oil brush"),
    ("crayon", "Crayon"),
    ("marker", "Marker"),
    ("natural_pencil", "Natural pencil"),
    ("watercolor", "Watercolor brush"),
]


class Editor(GObject.Object):
    __gsignals__ = {
        # pixels changed; optional dirty rectangle is passed via editor.dirty
        "image-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        # a different document, a new size or a new file name
        "document-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "tool-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "colors-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "options-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "zoom-changed": (GObject.SignalFlags.RUN_FIRST, None, (float, float)),
        "status-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "history-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "selection-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "text-editing-changed": (GObject.SignalFlags.RUN_FIRST, None, (bool,)),
    }

    def __init__(self, settings):
        super().__init__()
        from . import tools  # circular: tools need the editor type

        self.settings = settings
        self.doc = Document(settings["bmp_width"], settings["bmp_height"])
        self.color1 = (0, 0, 0)
        self.color2 = (255, 255, 255)
        self.custom_colors = [tuple(c) for c in settings["custom_colors"]][:CUSTOM_SLOTS]
        self.zoom = 1.0
        self.view = None  # CanvasView, set by the canvas
        self.context_menu_cb = None  # callable(wx, wy), set by the window
        self.selection = None
        self.transparent_selection = False
        self.shape_kind = "line"
        self.outline_style = "solid"
        self.fill_style = "none"
        self.brush_kind = "brush"
        self.size_index = {name: 1 if name in ("brush", "shape") else 0 for name in TOOL_SIZES}
        self.size_index["pencil"] = 0
        self.status_pos = None  # (x, y)
        self.status_size = None  # (w, h)
        self.tools = tools.create_tools(self)
        self.tool_name = "pencil"
        self.previous_tool = "pencil"

    # --- tools ---------------------------------------------------------------
    @property
    def tool(self):
        return self.tools[self.tool_name]

    def set_tool(self, name):
        if name == self.tool_name:
            return
        self.tool.deactivate()
        if name not in ("select", "freeselect"):
            self.commit_selection()
        if self.tool_name not in ("picker", "magnifier"):
            self.previous_tool = self.tool_name
        self.tool_name = name
        self.tool.activate()
        self.emit("tool-changed")
        self.invalidate()

    def set_brush(self, kind):
        self.brush_kind = kind
        if self.tool_name == "brush":
            self.emit("tool-changed")
        else:
            self.set_tool("brush")

    def set_shape(self, kind):
        self.commit_pending()
        self.shape_kind = kind
        if self.tool_name == "shape":
            self.emit("tool-changed")
        else:
            self.set_tool("shape")

    def size_key(self):
        name = self.tool_name
        if name == "brush":
            return self.brush_kind
        if name in TOOL_SIZES:
            return name
        return None

    def sizes(self):
        key = self.size_key()
        return TOOL_SIZES.get(key) if key else None

    def line_width(self, key=None):
        key = key or self.size_key()
        return TOOL_SIZES[key][self.size_index[key]]

    def set_size_index(self, index):
        key = self.size_key()
        if key is None:
            return
        self.size_index[key] = max(0, min(3, index))
        self.emit("options-changed")
        self.tool.options_changed()

    def step_size(self, delta):
        key = self.size_key()
        if key is not None:
            self.set_size_index(self.size_index[key] + delta)

    def set_outline_style(self, style):
        self.outline_style = style
        self.emit("options-changed")
        self.tool.options_changed()

    def set_fill_style(self, style):
        self.fill_style = style
        self.emit("options-changed")
        self.tool.options_changed()

    # --- colours ---------------------------------------------------------------
    def set_color(self, which, rgb):
        rgb = tuple(int(c) for c in rgb)
        if which == 1:
            self.color1 = rgb
        else:
            self.color2 = rgb
        self.emit("colors-changed")
        self.tool.options_changed()
        if self.selection and self.transparent_selection:
            self.invalidate()

    def add_custom_color(self, rgb):
        rgb = tuple(rgb)
        if rgb in self.custom_colors:
            return
        self.custom_colors.append(rgb)
        self.custom_colors = self.custom_colors[-CUSTOM_SLOTS:]
        self.settings["custom_colors"] = [list(c) for c in self.custom_colors]
        self.emit("colors-changed")

    def pick_color(self, x, y):
        surf = self.doc.surface
        if 0 <= x < surf.get_width() and 0 <= y < surf.get_height():
            surf.flush()
            return imageops.u32_to_rgb(imageops.array_view(surf)[int(y), int(x)])
        return None

    # --- display -----------------------------------------------------------------
    def invalidate(self, rect=None):
        if self.view:
            self.view.invalidate_image(rect)

    def changed(self, rect=None):
        """Picture pixels changed."""
        self.doc.modified = True
        self.invalidate(rect)
        self.emit("image-changed")
        self.emit("history-changed")

    def set_zoom(self, zoom, anchor=None):
        zoom = max(ZOOM_LEVELS[0], min(ZOOM_LEVELS[-1], zoom))
        if zoom == self.zoom:
            return
        ax, ay = anchor if anchor else (-1.0, -1.0)
        self.zoom = zoom
        self.emit("zoom-changed", ax, ay)

    def zoom_step(self, direction, anchor=None):
        if direction > 0:
            nxt = [z for z in ZOOM_LEVELS if z > self.zoom + 1e-9]
            target = nxt[0] if nxt else ZOOM_LEVELS[-1]
        else:
            prv = [z for z in ZOOM_LEVELS if z < self.zoom - 1e-9]
            target = prv[-1] if prv else ZOOM_LEVELS[0]
        self.set_zoom(target, anchor)

    def set_status(self, pos=..., size=...):
        if pos is not ...:
            self.status_pos = pos
        if size is not ...:
            self.status_size = size
        self.emit("status-changed")

    # --- pending work --------------------------------------------------------------
    def has_pending(self):
        return self.tool.has_pending() or self.selection is not None

    def commit_pending(self):
        self.tool.commit()
        self.commit_selection()

    def commit_selection(self):
        sel = self.selection
        if sel is None:
            return
        self.selection = None
        if sel.lifted and (sel.moved() or sel.src_rect is None or self.transparent_selection
                           or sel.content_changed):
            self.doc.push_undo()
            sel.apply(self.doc.surface, self.transparent_color())
            self.changed()
        else:
            self.invalidate()
        self.set_status(size=None)
        self.emit("selection-changed")

    def cancel_pending(self):
        """Drop uncommitted work (Esc, or Undo while something is pending)."""
        had = self.has_pending()
        self.tool.cancel()
        if self.selection is not None:
            self.selection = None
            self.emit("selection-changed")
        self.invalidate()
        self.set_status(size=None)
        return had

    def transparent_color(self):
        return self.color2 if self.transparent_selection else None

    def flatten(self):
        """Copy of the picture with any floating selection composited."""
        surf = imageops.copy_surface(self.doc.surface)
        if self.selection is not None and self.selection.lifted:
            self.selection.apply(surf, self.transparent_color())
        return surf

    # --- history -------------------------------------------------------------------
    def undo(self):
        if self.cancel_pending():
            self.emit("history-changed")
            return
        if self.doc.undo():
            self._after_history()

    def redo(self):
        self.commit_pending()
        if self.doc.redo():
            self._after_history()

    def _after_history(self):
        self.emit("document-changed")
        self.emit("image-changed")
        self.emit("history-changed")
        self.invalidate()

    def can_undo(self):
        return self.doc.can_undo() or self.has_pending()

    def can_redo(self):
        return self.doc.can_redo()

    # --- documents -----------------------------------------------------------------
    def set_document(self, doc):
        self.cancel_pending()
        self.doc = doc
        self.zoom = 1.0
        self.emit("document-changed")
        self.emit("zoom-changed", -1.0, -1.0)
        self.emit("image-changed")
        self.emit("history-changed")
        self.invalidate()

    def replace_picture(self, surface):
        """Swap in a new picture surface as one undoable step."""
        self.doc.replace_surface(surface)
        self.emit("document-changed")
        self.changed()

    def resize_canvas(self, w, h):
        w, h = max(1, int(w)), max(1, int(h))
        if (w, h) == (self.doc.width, self.doc.height):
            return
        self.commit_pending()
        self.replace_picture(imageops.crop_surface(self.doc.surface, 0, 0, w, h, self.color2))

    # --- selection ---------------------------------------------------------------------
    def set_selection(self, sel):
        self.selection = sel
        self.set_status(size=(sel.int_rect()[2], sel.int_rect()[3]) if sel else None)
        self.emit("selection-changed")
        self.invalidate()

    def select_all(self):
        self.commit_pending()
        self.set_tool("select")
        self.set_selection(Selection.from_rect(self.doc.surface, (0, 0, self.doc.width, self.doc.height),
                                               self.color2))

    def invert_selection(self):
        sel = self.selection
        w, h = self.doc.width, self.doc.height
        mask = np.ones((h, w), dtype=bool)
        if sel is not None:
            self.commit_selection()
            x, y, sw, sh = sel.int_rect()
            inner = np.ones((sh, sw), dtype=bool) if sel.mask is None else sel.mask
            if inner.shape != (sh, sw):
                inner = np.ones((sh, sw), dtype=bool)
            x0, y0 = max(0, x), max(0, y)
            x1, y1 = min(w, x + sw), min(h, y + sh)
            if x1 > x0 and y1 > y0:
                mask[y0:y1, x0:x1] &= ~inner[y0 - y:y1 - y, x0 - x:x1 - x]
        self.set_tool("select")
        self.set_selection(Selection.from_mask(self.doc.surface, mask, self.color2))

    def delete_selection(self):
        sel = self.selection
        if sel is None:
            return
        self.selection = None
        self.doc.push_undo()
        cr = cairo.Context(self.doc.surface)
        if sel.lifted:
            sel.draw_hole(cr)
        else:
            x, y, w, h = sel.src_rect
            cr.set_source_rgb(*imageops.rgb_float(self.color2))
            if sel.mask is None:
                cr.rectangle(x, y, w, h)
                cr.fill()
            else:
                cr.mask_surface(imageops.mask_surface(sel.mask), x, y)
        self.doc.surface.flush()
        self.set_status(size=None)
        self.emit("selection-changed")
        self.changed()

    def lift_selection(self):
        if self.selection is not None:
            self.selection.lift(self.color2)
        return self.selection

    def crop(self):
        sel = self.selection
        if sel is None:
            return
        flat = self.flatten() if sel.lifted else self.doc.surface
        x, y, w, h = sel.int_rect()
        cropped = imageops.crop_surface(flat, x, y, w, h, self.color2)
        mask = sel.mask
        if mask is not None and mask.shape == (h, w):
            # outside a free-form outline becomes the background colour
            arr = imageops.array_view(cropped)
            arr[~mask] = imageops.rgb_to_u32(self.color2)
            cropped.mark_dirty()
        self.selection = None
        self.emit("selection-changed")
        self.set_status(size=None)
        self.replace_picture(cropped)

    def paste_surface(self, surface, at=None):
        """Float pasted pixels at the top-left of the visible area."""
        self.commit_pending()
        self.set_tool("select")
        x, y = at if at else (self.view.visible_origin() if self.view else (0, 0))
        sel = Selection.floating(surface, x, y)
        sel.content_changed = True
        self.set_selection(sel)

    # --- whole-picture or selection transforms -------------------------------------------
    def _transform(self, sel_op, pic_op):
        if self.selection is not None:
            sel = self.lift_selection()
            sel_op(sel)
            sel.content_changed = True
            self.set_selection(sel)
        else:
            self.commit_pending()
            self.replace_picture(pic_op(self.doc.surface))

    def rotate(self, degrees):
        self._transform(lambda s: s.rotate(degrees), lambda p: imageops.rotate(p, degrees))

    def flip_horizontal(self):
        self._transform(lambda s: s.flip_horizontal(), imageops.flip_horizontal)

    def flip_vertical(self):
        self._transform(lambda s: s.flip_vertical(), imageops.flip_vertical)

    def resize_skew(self, w, h, deg_x, deg_y):
        def sel_op(s):
            if (w, h) != (s.int_rect()[2], s.int_rect()[3]):
                s.resize(w, h)
            if deg_x or deg_y:
                s.skew(deg_x, deg_y)

        def pic_op(p):
            out = p
            if (w, h) != (p.get_width(), p.get_height()):
                out = imageops.scale_surface(out, w, h)
            if deg_x or deg_y:
                out = imageops.skew_surface(out, deg_x, deg_y, self.color2)
            return out

        self._transform(sel_op, pic_op)

    def invert_colors(self):
        def pic_op(p):
            out = imageops.copy_surface(p)
            imageops.invert_colors(out)
            return out

        self._transform(lambda s: s.invert_colors(), pic_op)

    def set_monochrome(self, mono):
        if mono and not self.doc.monochrome:
            self.commit_pending()
            self.replace_picture(imageops.to_black_and_white(self.doc.surface))
        self.doc.monochrome = mono
