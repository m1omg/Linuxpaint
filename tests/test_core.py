"""Headless tests for the picture model, pixel operations and tools.

Run with:  python3 -m unittest discover -s tests
"""

import os
import sys
import tempfile
import unittest
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("PangoCairo", "1.0")

import cairo  # noqa: E402
import numpy as np  # noqa: E402
from gi.repository import Gdk  # noqa: E402
from PIL import Image  # noqa: E402

from paintbrush import imageops, shapes  # noqa: E402
from paintbrush.document import Document  # noqa: E402
from paintbrush.editor import BRUSHES, Editor  # noqa: E402
from paintbrush.settings import Settings  # noqa: E402
from paintbrush.tools import Pointer  # noqa: E402

WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
RED = (237, 28, 36)


def pixel(surf, x, y):
    surf.flush()
    return imageops.u32_to_rgb(imageops.array_view(surf)[y, x])


def count_color(surf, rgb):
    surf.flush()
    return int((imageops.array_view(surf) == imageops.rgb_to_u32(rgb)).sum())


class FakeView:
    """Stands in for CanvasView: 1:1 zoom, no margin."""

    def __init__(self, editor):
        self.editor = editor
        editor.view = self

    def to_widget(self, x, y):
        z = self.editor.zoom
        return x * z, y * z

    def to_image(self, wx, wy):
        z = self.editor.zoom
        return wx / z, wy / z

    def invalidate_image(self, rect=None):
        pass

    def viewport_size(self):
        return 400, 300

    def visible_origin(self):
        return 0, 0

    def get_window(self):
        return None


def make_editor(w=120, h=90):
    tmp = tempfile.mkdtemp()
    settings = Settings(os.path.join(tmp, "settings.json"))
    settings["bmp_width"], settings["bmp_height"] = w, h
    ed = Editor(settings)
    FakeView(ed)
    return ed


def ptr(x, y, button=1, state=0, double=False):
    return Pointer(x + 0.5, y + 0.5, x + 0.5, y + 0.5, button, state, double)


def drag(ed, points, button=1, state=0):
    tool = ed.tool
    tool.press(ptr(*points[0], button, state))
    for p in points[1:]:
        tool.motion(ptr(*p, button, state), True)
    tool.release(ptr(*points[-1], button, state))


class ImageOpsTests(unittest.TestCase):
    def test_flood_fill_matches_reference(self):
        rng = np.random.default_rng(3)
        mask = rng.random((60, 80)) < 0.42
        surf = imageops.new_surface(80, 60, WHITE)
        arr = imageops.array_view(surf)
        arr[mask] = imageops.rgb_to_u32(BLACK)
        surf.mark_dirty()
        seed = tuple(np.argwhere(~mask)[0])
        sy, sx = int(seed[0]), int(seed[1])
        # reference 4-connected BFS
        expect = np.zeros_like(mask)
        q = deque([(sx, sy)])
        while q:
            x, y = q.popleft()
            if 0 <= x < 80 and 0 <= y < 60 and not mask[y, x] and not expect[y, x]:
                expect[y, x] = True
                q.extend(((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))
        imageops.flood_fill(surf, sx, sy, RED)
        got = imageops.array_view(surf) == imageops.rgb_to_u32(RED)
        np.testing.assert_array_equal(got, expect)

    def test_flood_fill_same_color_is_noop(self):
        surf = imageops.new_surface(10, 10, WHITE)
        self.assertIsNone(imageops.flood_fill(surf, 3, 3, WHITE))

    def test_rotate_and_flip(self):
        surf = imageops.new_surface(4, 2, WHITE)
        arr = imageops.array_view(surf)
        arr[0, 0] = imageops.rgb_to_u32(RED)
        surf.mark_dirty()
        r = imageops.rotate(surf, 90)
        self.assertEqual((r.get_width(), r.get_height()), (2, 4))
        self.assertEqual(pixel(r, 1, 0), RED)  # top-left moves to top-right
        self.assertEqual(pixel(imageops.rotate(surf, 270), 0, 3), RED)
        self.assertEqual(pixel(imageops.rotate(surf, 180), 3, 1), RED)
        self.assertEqual(pixel(imageops.flip_horizontal(surf), 3, 0), RED)
        self.assertEqual(pixel(imageops.flip_vertical(surf), 0, 1), RED)

    def test_skew_grows_and_fills(self):
        surf = imageops.new_surface(40, 20, BLACK)
        out = imageops.skew_surface(surf, 30, 0, WHITE)
        self.assertGreater(out.get_width(), 40)
        self.assertEqual(out.get_height(), 20)
        self.assertEqual(pixel(out, out.get_width() - 1, 0), WHITE)

    def test_bmp_round_trip(self):
        img = Image.new("RGB", (37, 11))
        for x in range(37):
            for y in range(11):
                img.putpixel((x, y), (x * 7 % 256, y * 23 % 256, (x * y) % 256))
        surf = imageops.from_pil(img)
        with tempfile.TemporaryDirectory() as d:
            for fmt, mode_bits in (("bmp24", 24), ("bmp8", 8), ("bmp4", 4), ("bmp1", 1)):
                path = os.path.join(d, fmt + ".bmp")
                imageops.save_image(surf, path, fmt)
                with Image.open(path) as back:
                    back.load()
                    self.assertEqual(back.size, (37, 11))
                    self.assertEqual(back.info.get("bits", mode_bits if mode_bits != 24 else 24),
                                     mode_bits)
                    if fmt == "bmp24":
                        self.assertEqual(list(back.convert("RGB").getdata()), list(img.getdata()))

    def test_save_and_load_formats(self):
        surf = imageops.new_surface(16, 9, RED)
        with tempfile.TemporaryDirectory() as d:
            for _label, key, exts in imageops.SAVE_FORMATS:
                path = os.path.join(d, "x." + exts[0])
                imageops.save_image(surf, path, key)
                back, fmt = imageops.load_image(path)
                self.assertEqual((back.get_width(), back.get_height()), (16, 9))
                if key in ("png", "bmp24", "tiff", "webp"):
                    self.assertEqual(pixel(back, 5, 5), RED)
                    self.assertEqual(fmt, key)

    def test_alpha_png_flattens_on_white(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.png")
            Image.new("RGBA", (4, 4), (0, 0, 0, 0)).save(path)
            surf, _ = imageops.load_image(path)
            self.assertEqual(pixel(surf, 1, 1), WHITE)


class DocumentTests(unittest.TestCase):
    def test_undo_redo(self):
        doc = Document(10, 10)
        doc.push_undo()
        imageops.flood_fill(doc.surface, 0, 0, RED)
        self.assertEqual(pixel(doc.surface, 5, 5), RED)
        self.assertTrue(doc.undo())
        self.assertEqual(pixel(doc.surface, 5, 5), WHITE)
        self.assertTrue(doc.redo())
        self.assertEqual(pixel(doc.surface, 5, 5), RED)
        self.assertFalse(doc.redo())

    def test_save_sets_path_and_clears_modified(self):
        doc = Document(10, 10)
        doc.push_undo()
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "pic.png")
            doc.save(path)
            self.assertFalse(doc.modified)
            self.assertEqual(doc.title, "pic.png")
            self.assertTrue(doc.file_size > 0)
            self.assertEqual(Document.open(path).width, 10)


class ToolTests(unittest.TestCase):
    def test_pencil_draws_and_undo(self):
        ed = make_editor()
        ed.set_tool("pencil")
        drag(ed, [(10, 10), (30, 10)])
        self.assertEqual(pixel(ed.doc.surface, 20, 10), BLACK)
        self.assertEqual(count_color(ed.doc.surface, BLACK), 21)
        ed.undo()
        self.assertEqual(count_color(ed.doc.surface, BLACK), 0)

    def test_right_button_uses_color2(self):
        ed = make_editor()
        ed.set_color(2, RED)
        ed.set_tool("pencil")
        drag(ed, [(5, 5), (5, 8)], button=3)
        self.assertEqual(pixel(ed.doc.surface, 5, 6), RED)

    def test_fill_and_picker(self):
        ed = make_editor()
        ed.set_color(1, RED)
        ed.set_tool("fill")
        ed.tool.press(ptr(3, 3))
        self.assertEqual(count_color(ed.doc.surface, RED), 120 * 90)
        ed.set_color(1, BLACK)
        ed.set_tool("picker")
        ed.tool.press(ptr(50, 50))
        self.assertEqual(ed.color1, RED)
        self.assertEqual(ed.tool_name, "fill")  # returns to the previous tool

    def test_eraser_and_color_eraser(self):
        ed = make_editor()
        ed.set_tool("fill")
        ed.tool.press(ptr(0, 0))  # all black
        ed.set_tool("eraser")
        drag(ed, [(20, 20), (40, 20)])
        self.assertEqual(pixel(ed.doc.surface, 30, 20), WHITE)
        ed.set_color(1, WHITE)
        ed.set_color(2, RED)
        drag(ed, [(20, 20), (40, 20)], button=3)  # replace colour 1 with colour 2
        self.assertEqual(pixel(ed.doc.surface, 30, 20), RED)
        self.assertEqual(pixel(ed.doc.surface, 60, 60), BLACK)

    def test_all_brushes_paint(self):
        for kind, _label in BRUSHES:
            ed = make_editor()
            ed.set_brush(kind)
            ed.set_size_index(3)
            drag(ed, [(20, 40), (40, 42), (60, 44), (80, 46)])
            changed = 120 * 90 - count_color(ed.doc.surface, WHITE)
            self.assertGreater(changed, 10, kind)
            self.assertTrue(ed.doc.can_undo(), kind)

    def test_all_shapes_render(self):
        for kind, _label in shapes.SHAPES:
            ed = make_editor()
            ed.set_shape(kind)
            ed.set_fill_style("solid")
            ed.set_color(2, RED)
            if kind == "polygon":
                drag(ed, [(10, 10), (60, 10)])
                ed.tool.press(ptr(60, 60))
                ed.tool.release(ptr(60, 60))
                ed.tool.press(ptr(10, 10))  # back to the start closes it
                ed.tool.release(ptr(10, 10))
            elif kind == "curve":
                drag(ed, [(10, 70), (100, 70)])
                drag(ed, [(50, 10), (50, 10)])
                drag(ed, [(80, 20), (80, 20)])
            else:
                drag(ed, [(10, 10), (100, 80)])
            ed.commit_pending()
            self.assertGreater(count_color(ed.doc.surface, BLACK), 20, kind)
            if kind not in ("line", "curve"):
                self.assertGreater(count_color(ed.doc.surface, RED), 50, kind)

    def test_shape_stays_editable_until_commit(self):
        ed = make_editor()
        ed.set_shape("rectangle")
        drag(ed, [(10, 10), (30, 30)])
        self.assertTrue(ed.tool.has_pending())
        self.assertEqual(count_color(ed.doc.surface, BLACK), 0)
        # drag the bottom-right handle out
        ed.tool.press(ptr(30, 30))
        ed.tool.motion(ptr(50, 50), True)
        ed.tool.release(ptr(50, 50))
        ed.set_color(1, RED)  # recolours the pending shape
        ed.commit_pending()
        self.assertEqual(pixel(ed.doc.surface, 50, 30), RED)
        self.assertEqual(pixel(ed.doc.surface, 10, 10), RED)

    def test_undo_cancels_pending_shape(self):
        ed = make_editor()
        ed.set_shape("oval")
        drag(ed, [(10, 10), (60, 60)])
        ed.undo()
        self.assertFalse(ed.tool.has_pending())
        ed.commit_pending()
        self.assertEqual(count_color(ed.doc.surface, BLACK), 0)

    def test_text_tool(self):
        ed = make_editor(300, 100)
        ed.set_tool("text")
        drag(ed, [(10, 10), (200, 60)])
        self.assertTrue(ed.tool.has_pending())
        ed.tool.insert("Hello")
        self.assertEqual(ed.tool.text, "Hello")
        ed.tool.cursor_pos = ed.tool.anchor = 1
        ed.tool.insert("a")
        self.assertEqual(ed.tool.text, "Haello")
        ed.commit_pending()
        self.assertGreater(300 * 100 - count_color(ed.doc.surface, WHITE), 30)

    def test_text_tool_keys(self):
        ed = make_editor(300, 100)
        ed.set_tool("text")
        drag(ed, [(10, 10), (200, 60)])
        tool = ed.tool

        def key(keyval, state=0):
            ev = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
            ev.keyval = keyval
            ev.state = state
            return tool.key_press(ev)

        for ch in "abc":
            key(Gdk.unicode_to_keyval(ord(ch)))
        key(Gdk.KEY_BackSpace)
        key(Gdk.KEY_Left)
        key(Gdk.KEY_Return)
        self.assertEqual(tool.text, "a\nb")
        key(Gdk.KEY_a, Gdk.ModifierType.CONTROL_MASK)
        key(Gdk.unicode_to_keyval(ord("z")))
        self.assertEqual(tool.text, "z")


class SelectionTests(unittest.TestCase):
    def _red_block(self, ed):
        cr = cairo.Context(ed.doc.surface)
        cr.set_source_rgb(*imageops.rgb_float(RED))
        cr.rectangle(10, 10, 20, 20)
        cr.fill()
        ed.doc.surface.flush()

    def test_move_selection_leaves_background(self):
        ed = make_editor()
        self._red_block(ed)
        ed.set_tool("select")
        drag(ed, [(10, 10), (30, 30)])
        self.assertIsNotNone(ed.selection)
        self.assertEqual(ed.selection.int_rect(), (10, 10, 20, 20))
        drag(ed, [(15, 15), (65, 45)])  # move by (50, 30)
        ed.commit_selection()
        self.assertEqual(pixel(ed.doc.surface, 15, 15), WHITE)
        self.assertEqual(pixel(ed.doc.surface, 65, 45), RED)
        ed.undo()
        self.assertEqual(pixel(ed.doc.surface, 15, 15), RED)

    def test_ctrl_drag_duplicates(self):
        ed = make_editor()
        self._red_block(ed)
        ed.set_tool("select")
        drag(ed, [(10, 10), (30, 30)])
        drag(ed, [(15, 15), (65, 45)], state=Gdk.ModifierType.CONTROL_MASK)
        ed.commit_selection()
        self.assertEqual(pixel(ed.doc.surface, 15, 15), RED)
        self.assertEqual(pixel(ed.doc.surface, 65, 45), RED)

    def test_transparent_selection(self):
        ed = make_editor()
        self._red_block(ed)
        ed.set_tool("select")
        drag(ed, [(0, 0), (40, 40)])
        ed.transparent_selection = True
        # paint a black area where the selection will land
        cr = cairo.Context(ed.doc.surface)
        cr.rectangle(60, 0, 60, 60)
        cr.fill()
        ed.doc.surface.flush()
        drag(ed, [(5, 5), (75, 5)])  # move right by 70
        ed.commit_selection()
        self.assertEqual(pixel(ed.doc.surface, 85, 20), RED)  # block kept
        self.assertEqual(pixel(ed.doc.surface, 72, 5), BLACK)  # white knocked out

    def test_crop_rotate_delete_invert(self):
        ed = make_editor()
        self._red_block(ed)
        ed.set_tool("select")
        drag(ed, [(10, 10), (30, 40)])
        ed.crop()
        self.assertEqual((ed.doc.width, ed.doc.height), (20, 30))
        ed.rotate(90)
        self.assertEqual((ed.doc.width, ed.doc.height), (30, 20))
        ed.select_all()
        ed.delete_selection()
        self.assertEqual(count_color(ed.doc.surface, WHITE), 600)
        ed.undo()
        ed.invert_colors()
        # after the clockwise turn the red block occupies the right-hand side
        self.assertEqual(pixel(ed.doc.surface, 25, 5), (18, 227, 219))
        self.assertEqual(pixel(ed.doc.surface, 5, 5), BLACK)

    def test_free_form_selection(self):
        ed = make_editor()
        self._red_block(ed)
        ed.set_tool("freeselect")
        drag(ed, [(10, 10), (30, 10), (10, 30)])  # triangle over the block
        sel = ed.selection
        self.assertIsNotNone(sel)
        self.assertIsNotNone(sel.mask)
        ed.delete_selection()
        self.assertEqual(pixel(ed.doc.surface, 12, 12), WHITE)
        self.assertEqual(pixel(ed.doc.surface, 28, 28), RED)  # outside the triangle

    def test_invert_selection_and_paste(self):
        ed = make_editor()
        ed.set_tool("select")
        drag(ed, [(10, 10), (30, 30)])
        ed.invert_selection()
        ed.delete_selection()  # removes everything except the original square
        ed.set_tool("fill")
        ed.set_color(1, RED)
        ed.tool.press(ptr(20, 20))
        self.assertEqual(count_color(ed.doc.surface, RED), 120 * 90)
        block = imageops.new_surface(5, 5, BLACK)
        ed.paste_surface(block, (100, 70))
        ed.commit_selection()
        self.assertEqual(pixel(ed.doc.surface, 102, 72), BLACK)

    def test_resize_canvas_and_skew(self):
        ed = make_editor()
        ed.set_color(2, RED)
        ed.resize_canvas(150, 100)
        self.assertEqual(pixel(ed.doc.surface, 140, 95), RED)
        self.assertEqual(pixel(ed.doc.surface, 5, 5), WHITE)
        ed.resize_skew(75, 50, 0, 0)
        self.assertEqual((ed.doc.width, ed.doc.height), (75, 50))
        ed.resize_skew(75, 50, 20, 0)
        self.assertGreater(ed.doc.width, 75)


if __name__ == "__main__":
    unittest.main()
