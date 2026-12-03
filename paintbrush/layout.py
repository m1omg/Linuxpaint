"""A minimal GTK container that leaves the layout to its subclass."""

from gi.repository import Gdk, Gtk


class SimpleContainer(Gtk.Fixed):
    """Holds children; subclasses measure and place them in
    do_get_preferred_width/height and do_size_allocate.

    It is built on Gtk.Fixed so that GTK keeps the list of children. A
    Python container that kept its own list would lose it when GTK
    disposes the widget after its Python wrapper is gone, and its children
    would then never be destroyed."""

    def add_child(self, widget):
        self.put(widget, 0, 0)  # the position is ignored: the subclass places it

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.CONSTANT_SIZE


def place(widget, x, y, width, height):
    """Allocate a child. GTK wants it measured first, so measure it."""
    widget.get_preferred_width()
    widget.get_preferred_height()
    rect = Gdk.Rectangle()
    rect.x, rect.y, rect.width, rect.height = x, y, width, height
    widget.size_allocate(rect)
