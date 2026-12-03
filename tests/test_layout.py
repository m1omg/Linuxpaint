"""The main window can be made small: ribbon groups collapse into drop-down
buttons and the status bar shrinks, instead of holding the window wide."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from paintbrush import app, theme  # noqa: E402
from paintbrush.panels import StatusCells  # noqa: E402
from paintbrush.ribbon import RibbonPage  # noqa: E402
from paintbrush.settings import Settings  # noqa: E402

HAVE_DISPLAY = Gtk.init_check(None)[0]


class FakeGroup:
    def __init__(self, name, rank, open_=False):
        self.name, self.rank, self.open = name, rank, open_

    def is_open(self):
        return self.open


def collapse(sizes, width):
    return sorted(g.name for g in RibbonPage.choose_collapsed(sizes, width))


class CollapseChoiceTest(unittest.TestCase):
    def setUp(self):
        # (group, expanded width, collapsed width, separator width)
        self.a = FakeGroup("a", 0)
        self.b = FakeGroup("b", 1)
        self.c = FakeGroup("c", 2)
        self.sizes = [(self.a, 100, 50, 1), (self.b, 300, 50, 1), (self.c, 100, 50, 1)]

    def test_nothing_collapses_when_everything_fits(self):
        self.assertEqual(collapse(self.sizes, 503), [])

    def test_lowest_rank_collapses_first(self):
        self.assertEqual(collapse(self.sizes, 460), ["a"])

    def test_group_reopens_when_a_wider_one_made_room(self):
        # a (saves 50) is not enough, b (saves 250) is; then a fits again.
        self.assertEqual(collapse(self.sizes, 400), ["b"])

    def test_everything_collapses_when_nothing_else_fits(self):
        self.assertEqual(collapse(self.sizes, 100), ["a", "b", "c"])

    def test_group_without_rank_never_collapses(self):
        fixed = FakeGroup("fixed", None)
        sizes = self.sizes + [(fixed, 80, 40, 1)]
        self.assertNotIn("fixed", collapse(sizes, 10))

    def test_open_drop_down_stays_collapsed(self):
        self.a.open = True
        self.assertEqual(collapse(self.sizes, 1000), ["a"])


class StatusCellsShareTest(unittest.TestCase):
    # [minimum, text, full, separator] widths: two empty cells around one with text
    ROWS = [[8, 8, 158, 1], [20, 105, 158, 1], [8, 8, 138, 1]]

    def share(self, width):
        return StatusCells.share([list(r) for r in self.ROWS], width)

    def test_full_width_when_there_is_room(self):
        self.assertEqual(self.share(457), [158, 158, 138])

    def test_text_stays_whole_before_empty_cells_lose_their_space(self):
        widths = self.share(200)
        self.assertGreaterEqual(widths[1], 105)
        self.assertEqual(sum(widths) + 3, 200)

    def test_text_shrinks_only_when_it_must(self):
        widths = self.share(60)
        self.assertEqual(widths[0], 8)
        self.assertEqual(widths[2], 8)
        self.assertEqual(sum(widths) + 3, 60)


class _App(app.Application):
    """The real main window, with throwaway settings."""

    def __init__(self, check):
        super().__init__()
        self.check = check
        self.error = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.settings = Settings(os.path.join(tempfile.mkdtemp(), "settings.json"))
        self.theme = theme.Theme("light")

    def do_activate(self):
        win = app.MainWindow(self, self.settings)
        win.present()
        steps = self.check(win)

        def step():
            try:
                delay = next(steps)
            except StopIteration:
                delay = None
            except Exception as exc:  # reported by the test
                self.error = exc
                delay = None
            if delay is None:
                win.destroy()
                self.quit()
                return False
            GLib.timeout_add(delay, step)
            return False

        GLib.timeout_add(300, step)


@unittest.skipUnless(HAVE_DISPLAY, "needs a display")
class WindowSizeTest(unittest.TestCase):
    def run_app(self, check):
        application = _App(check)
        application.run([])
        if application.error:
            raise application.error

    def test_window_minimum_size_is_small(self):
        def check(win):
            min_w, min_h = win.get_preferred_width()[0], win.get_preferred_height()[0]
            # Before collapsing groups the ribbon alone needed about 1150px.
            self.assertLess(min_w, 600)
            self.assertLess(min_h, 400)
            yield 0
        self.run_app(check)

    def test_groups_collapse_when_narrow_and_return_when_wide(self):
        def collapsed(win):
            page = win.ribbon.pages[0]
            return [g.title for g in page.groups if g.button.get_child_visible()]

        def check(win):
            self.assertEqual(collapsed(win), [])
            win.resize(520, 400)
            yield 400
            self.assertLess(win.get_size()[0], 600)
            self.assertIn("Shapes", collapsed(win))
            self.assertNotIn("Size", collapsed(win))  # a single button never collapses
            win.resize(1300, 400)
            yield 400
            self.assertEqual(collapsed(win), [])
        self.run_app(check)


if __name__ == "__main__":
    unittest.main()
