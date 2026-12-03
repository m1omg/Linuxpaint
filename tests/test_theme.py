"""Light/dark appearance: detection rules, colour tokens and the ribbon CSS."""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from paintbrush import theme  # noqa: E402


class DetectionTest(unittest.TestCase):
    def test_any_dark_signal_wins(self):
        light = lambda: False  # noqa: E731
        dark = lambda: True  # noqa: E731
        self.assertTrue(theme.prefers_dark(1, None, light))  # portal says dark
        self.assertTrue(theme.prefers_dark(None, "prefer-dark", light))  # GNOME key
        self.assertTrue(theme.prefers_dark(0, "default", dark))  # dark GTK theme
        self.assertFalse(theme.prefers_dark(2, "default", light))
        self.assertFalse(theme.prefers_dark(None, None, light))

    def test_theme_only_measured_when_needed(self):
        def boom():
            raise AssertionError("theme should not be measured")
        self.assertTrue(theme.prefers_dark(1, None, boom))


class TokenTest(unittest.TestCase):
    def test_palettes_match(self):
        self.assertEqual(set(theme.LIGHT), set(theme.DARK))

    def test_every_token_used_by_css_is_defined(self):
        used = set(re.findall(r"@pb_(\w+)", theme.RULES))
        self.assertTrue(used)
        self.assertLessEqual(used, set(theme.LIGHT))
        for dark in (False, True):
            css = theme.css(dark).decode()
            for name in used:
                self.assertIn("@define-color pb_%s " % name, css)

    def test_parse(self):
        self.assertEqual(theme.parse("#ff0000"), (1.0, 0.0, 0.0, 1.0))
        r, g, b, a = theme.parse("#00000080")
        self.assertAlmostEqual(a, 128 / 255)
        self.assertIn("rgba(0,0,0,0.502)", theme.css(True).decode())

    def test_color_follows_mode(self):
        saved = theme._dark
        try:
            theme._dark = False
            light = theme.color("workspace")
            theme._dark = True
            dark = theme.color("workspace")
        finally:
            theme._dark = saved
        self.assertGreater(sum(light[:3]), sum(dark[:3]))

    def test_no_rule_colours_labels(self):
        """GTK hangs a drop-down menu's style node under the button that opens it.
        A rule such as '.ribbon button label { color: ... }' therefore also colours
        the menu's items. That made the File menu white on white."""
        for selector, body in re.findall(r"([^{}]+)\{([^}]*)\}", theme.RULES):
            if re.search(r"(^|[^-])color\s*:", body):
                # element names only; class names such as .group-label are fine
                self.assertNotRegex(selector, r"(^|[\s>+~])label\b", selector.strip())
                self.assertNotRegex(selector, r"(^|[\s>+~])menu(item)?\b", selector.strip())

    def test_regression_rule_would_be_caught(self):
        bad = ".ribbon .file-button label { color: #ffffff; }"
        selector, body = re.findall(r"([^{}]+)\{([^}]*)\}", bad)[0]
        self.assertRegex(selector, r"(^|[\s>+~])label\b")


@unittest.skipIf(Gdk.Screen.get_default() is None, "needs a display (e.g. broadwayd)")
class MeasureTest(unittest.TestCase):
    def test_builtin_themes(self):
        self.assertFalse(theme.Theme._measure_theme("Adwaita", None))
        self.assertTrue(theme.Theme._measure_theme("Adwaita", "dark"))

    def test_unknown_theme_falls_back_to_name(self):
        self.assertTrue(theme.Theme._measure_theme("No-Such-Theme-Dark", None))
        self.assertFalse(theme.Theme._measure_theme("No-Such-Theme", None))


if __name__ == "__main__":
    unittest.main()
