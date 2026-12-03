"""Modal dialogs: image properties, resize/skew, colour editing and prompts."""

import datetime

from gi.repository import Gdk, Gtk

from .imageops import MAX_DIMENSION
from .settings import DEFAULTS

UNITS = [("inches", "Inches"), ("centimeters", "Centimeters"), ("pixels", "Pixels")]


def _px_to_unit(px, unit, dpi):
    if unit == "inches":
        return px / dpi
    if unit == "centimeters":
        return px / dpi * 2.54
    return px


def _unit_to_px(value, unit, dpi):
    if unit == "inches":
        return value * dpi
    if unit == "centimeters":
        return value / 2.54 * dpi
    return value


def _human_size(n):
    if n is None:
        return "Not available"
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "bytes" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return str(n)


def _frame(title, child):
    frame = Gtk.Frame(label=title)
    child.set_margin_start(8)
    child.set_margin_end(8)
    child.set_margin_top(4)
    child.set_margin_bottom(8)
    frame.add(child)
    return frame


def _dialog(parent, title):
    dlg = Gtk.Dialog(title=title, transient_for=parent, modal=True, use_header_bar=False)
    dlg.set_resizable(False)
    area = dlg.get_content_area()
    area.set_spacing(8)
    area.set_margin_start(10)
    area.set_margin_end(10)
    area.set_margin_top(10)
    return dlg, area


class PropertiesDialog:
    def __init__(self, parent, editor):
        self.editor = editor
        doc = editor.doc
        self.dpi = doc.dpi
        self.unit = editor.settings["unit_setting"]
        dlg, area = _dialog(parent, "Image Properties")
        self.dialog = dlg

        info = Gtk.Grid(column_spacing=16, row_spacing=4)
        saved = ("Not available" if not doc.saved_time else
                 datetime.datetime.fromtimestamp(doc.saved_time).strftime("%x %X"))
        rows = [("Last saved:", saved if doc.path else "Not available"),
                ("Size on disk:", _human_size(doc.file_size) if doc.path else "Not available"),
                ("Resolution:", "%d DPI" % doc.dpi)]
        for i, (k, v) in enumerate(rows):
            info.attach(Gtk.Label(label=k, xalign=0), 0, i, 1, 1)
            info.attach(Gtk.Label(label=v, xalign=0, selectable=True), 1, i, 1, 1)
        area.pack_start(_frame("File attributes", info), False, False, 0)

        mid = Gtk.Box(spacing=8, homogeneous=True)
        units_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        group = None
        self.unit_buttons = {}
        for key, label in UNITS:
            rb = Gtk.RadioButton.new_with_label_from_widget(group, label)
            group = group or rb
            rb.set_active(key == self.unit)
            rb.connect("toggled", self._on_unit, key)
            units_box.pack_start(rb, False, False, 0)
            self.unit_buttons[key] = rb
        mid.pack_start(_frame("Units", units_box), True, True, 0)
        colors_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.bw = Gtk.RadioButton.new_with_label_from_widget(None, "Black and white")
        self.color = Gtk.RadioButton.new_with_label_from_widget(self.bw, "Color")
        (self.bw if doc.monochrome else self.color).set_active(True)
        colors_box.pack_start(self.bw, False, False, 0)
        colors_box.pack_start(self.color, False, False, 0)
        mid.pack_start(_frame("Colors", colors_box), True, True, 0)
        area.pack_start(mid, False, False, 0)

        size = Gtk.Grid(column_spacing=8, row_spacing=6)
        self.width = Gtk.SpinButton()
        self.height = Gtk.SpinButton()
        for i, (label, spin) in enumerate((("Width:", self.width), ("Height:", self.height))):
            spin.set_numeric(True)
            spin.set_width_chars(8)
            size.attach(Gtk.Label(label=label, xalign=0), 0, i, 1, 1)
            size.attach(spin, 1, i, 1, 1)
        default = Gtk.Button(label="Default")
        default.set_valign(Gtk.Align.CENTER)
        default.connect("clicked", self._on_default)
        size.attach(default, 2, 0, 1, 2)
        area.pack_start(size, False, False, 4)
        self.px = (doc.width, doc.height)
        self._load_spins()

        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        ok = dlg.add_button("OK", Gtk.ResponseType.OK)
        ok.grab_default()
        dlg.set_default_response(Gtk.ResponseType.OK)
        dlg.show_all()

    def _load_spins(self):
        digits = 0 if self.unit == "pixels" else 2
        for spin, px in ((self.width, self.px[0]), (self.height, self.px[1])):
            spin.set_digits(digits)
            step = 1 if digits == 0 else 0.01
            top = _px_to_unit(MAX_DIMENSION, self.unit, self.dpi)
            spin.set_range(step, top)
            spin.set_increments(step, step * 10)
            spin.set_value(_px_to_unit(px, self.unit, self.dpi))

    def _read_px(self):
        return (max(1, round(_unit_to_px(self.width.get_value(), self.unit, self.dpi))),
                max(1, round(_unit_to_px(self.height.get_value(), self.unit, self.dpi))))

    def _on_unit(self, button, key):
        if button.get_active():
            self.px = self._read_px()
            self.unit = key
            self._load_spins()

    def _on_default(self, _btn):
        self.px = (DEFAULTS["bmp_width"], DEFAULTS["bmp_height"])
        self._load_spins()

    def run(self):
        resp = self.dialog.run()
        result = None
        if resp == Gtk.ResponseType.OK:
            w, h = self._read_px()
            result = {"width": w, "height": h, "unit": self.unit, "mono": self.bw.get_active()}
        self.dialog.destroy()
        return result


class ResizeDialog:
    def __init__(self, parent, base_w, base_h):
        self.base = (base_w, base_h)
        dlg, area = _dialog(parent, "Resize and Skew")
        self.dialog = dlg
        self.busy = False

        resize = Gtk.Grid(column_spacing=8, row_spacing=6)
        resize.attach(Gtk.Label(label="By:", xalign=0), 0, 0, 1, 1)
        self.by_pct = Gtk.RadioButton.new_with_label_from_widget(None, "Percentage")
        self.by_px = Gtk.RadioButton.new_with_label_from_widget(self.by_pct, "Pixels")
        resize.attach(self.by_pct, 1, 0, 1, 1)
        resize.attach(self.by_px, 2, 0, 1, 1)
        self.horiz = Gtk.SpinButton.new_with_range(1, 500, 1)
        self.vert = Gtk.SpinButton.new_with_range(1, 500, 1)
        resize.attach(Gtk.Label(label="Horizontal:", xalign=0), 0, 1, 1, 1)
        resize.attach(self.horiz, 1, 1, 2, 1)
        resize.attach(Gtk.Label(label="Vertical:", xalign=0), 0, 2, 1, 1)
        resize.attach(self.vert, 1, 2, 2, 1)
        self.keep = Gtk.CheckButton(label="Maintain aspect ratio")
        self.keep.set_active(True)
        resize.attach(self.keep, 0, 3, 3, 1)
        area.pack_start(_frame("Resize", resize), False, False, 0)

        skew = Gtk.Grid(column_spacing=8, row_spacing=6)
        self.skew_h = Gtk.SpinButton.new_with_range(-89, 89, 1)
        self.skew_v = Gtk.SpinButton.new_with_range(-89, 89, 1)
        self.skew_h.set_value(0)
        self.skew_v.set_value(0)
        skew.attach(Gtk.Label(label="Horizontal:", xalign=0), 0, 0, 1, 1)
        skew.attach(self.skew_h, 1, 0, 1, 1)
        skew.attach(Gtk.Label(label="Vertical:", xalign=0), 0, 1, 1, 1)
        skew.attach(self.skew_v, 1, 1, 1, 1)
        area.pack_start(_frame("Skew (Degrees)", skew), False, False, 0)

        self._set_mode()
        self.by_pct.connect("toggled", lambda *_: self._set_mode())
        self.horiz.connect("value-changed", self._on_value, True)
        self.vert.connect("value-changed", self._on_value, False)
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dlg.add_button("OK", Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.OK)
        for spin in (self.horiz, self.vert, self.skew_h, self.skew_v):
            spin.set_activates_default(True)
        dlg.show_all()

    def _set_mode(self):
        self.busy = True
        if self.by_pct.get_active():
            for spin in (self.horiz, self.vert):
                spin.set_range(1, 500)
                spin.set_value(100)
        else:
            self.horiz.set_range(1, MAX_DIMENSION)
            self.vert.set_range(1, MAX_DIMENSION)
            self.horiz.set_value(self.base[0])
            self.vert.set_value(self.base[1])
        self.busy = False

    def _on_value(self, spin, horizontal):
        if self.busy or not self.keep.get_active():
            return
        self.busy = True
        bw, bh = self.base
        if self.by_pct.get_active():
            (self.vert if horizontal else self.horiz).set_value(spin.get_value())
        elif horizontal:
            self.vert.set_value(max(1, round(spin.get_value() * bh / bw)))
        else:
            self.horiz.set_value(max(1, round(spin.get_value() * bw / bh)))
        self.busy = False

    def run(self):
        resp = self.dialog.run()
        result = None
        if resp == Gtk.ResponseType.OK:
            bw, bh = self.base
            if self.by_pct.get_active():
                w = max(1, round(bw * self.horiz.get_value() / 100))
                h = max(1, round(bh * self.vert.get_value() / 100))
            else:
                w, h = int(self.horiz.get_value()), int(self.vert.get_value())
            result = (min(w, MAX_DIMENSION), min(h, MAX_DIMENSION),
                      int(self.skew_h.get_value()), int(self.skew_v.get_value()))
        self.dialog.destroy()
        return result


def ask_save_changes(parent, title):
    dlg = Gtk.MessageDialog(transient_for=parent, modal=True,
                            message_type=Gtk.MessageType.WARNING,
                            text="Do you want to save changes to %s?" % title)
    dlg.set_title("Paintbrush")
    dlg.add_button("Don't Save", Gtk.ResponseType.NO)
    dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
    dlg.add_button("Save", Gtk.ResponseType.YES)
    dlg.set_default_response(Gtk.ResponseType.YES)
    resp = dlg.run()
    dlg.destroy()
    return {Gtk.ResponseType.YES: "save", Gtk.ResponseType.NO: "discard"}.get(resp, "cancel")


def ask_enlarge(parent):
    dlg = Gtk.MessageDialog(transient_for=parent, modal=True,
                            message_type=Gtk.MessageType.QUESTION,
                            text="The pasted image is larger than the picture.",
                            secondary_text="Would you like the picture enlarged to fit it?")
    dlg.set_title("Paintbrush")
    dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
    dlg.add_button("No", Gtk.ResponseType.NO)
    dlg.add_button("Yes", Gtk.ResponseType.YES)
    dlg.set_default_response(Gtk.ResponseType.YES)
    resp = dlg.run()
    dlg.destroy()
    return {Gtk.ResponseType.YES: "yes", Gtk.ResponseType.NO: "no"}.get(resp, "cancel")


def confirm(parent, text, secondary=None, ok_label="OK"):
    dlg = Gtk.MessageDialog(transient_for=parent, modal=True,
                            message_type=Gtk.MessageType.WARNING, text=text,
                            secondary_text=secondary)
    dlg.set_title("Paintbrush")
    dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
    dlg.add_button(ok_label, Gtk.ResponseType.OK)
    dlg.set_default_response(Gtk.ResponseType.OK)
    resp = dlg.run()
    dlg.destroy()
    return resp == Gtk.ResponseType.OK


def error(parent, text, secondary=None):
    dlg = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.ERROR,
                            buttons=Gtk.ButtonsType.OK, text=text, secondary_text=secondary)
    dlg.set_title("Paintbrush")
    dlg.run()
    dlg.destroy()


def edit_color(parent, rgb):
    dlg = Gtk.ColorChooserDialog(title="Edit Colors", transient_for=parent, modal=True)
    dlg.set_use_alpha(False)
    rgba = Gdk.RGBA()
    rgba.red, rgba.green, rgba.blue, rgba.alpha = rgb[0] / 255, rgb[1] / 255, rgb[2] / 255, 1
    dlg.set_rgba(rgba)
    dlg.props.show_editor = True
    resp = dlg.run()
    result = None
    if resp == Gtk.ResponseType.OK:
        c = dlg.get_rgba()
        result = (round(c.red * 255), round(c.green * 255), round(c.blue * 255))
    dlg.destroy()
    return result
