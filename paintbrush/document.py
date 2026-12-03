"""The picture being edited plus its undo history."""

import os
import time

from . import imageops

UNDO_LEVELS = 50
UNDO_BYTES = 768 * 1024 * 1024


class Snapshot:
    __slots__ = ("surface", "nbytes")

    def __init__(self, surface):
        self.surface = imageops.copy_surface(surface)
        self.nbytes = surface.get_stride() * surface.get_height()


class Document:
    def __init__(self, width=1152, height=648, background=(255, 255, 255)):
        self.surface = imageops.new_surface(width, height, background)
        self.path = None
        self.format = "png"
        self.dpi = 96
        self.monochrome = False
        self.modified = False
        self.saved_time = None
        self.file_size = None
        self._undo = []
        self._redo = []

    # --- geometry ---------------------------------------------------------
    @property
    def width(self):
        return self.surface.get_width()

    @property
    def height(self):
        return self.surface.get_height()

    @property
    def title(self):
        return os.path.basename(self.path) if self.path else "Untitled"

    # --- undo -------------------------------------------------------------
    def push_undo(self):
        """Remember the current picture before it is changed."""
        self._undo.append(Snapshot(self.surface))
        self._redo.clear()
        self._trim()
        self.modified = True

    def _trim(self):
        total = sum(s.nbytes for s in self._undo)
        while self._undo and (len(self._undo) > UNDO_LEVELS or total > UNDO_BYTES):
            total -= self._undo.pop(0).nbytes

    def can_undo(self):
        return bool(self._undo)

    def can_redo(self):
        return bool(self._redo)

    def undo(self):
        if not self._undo:
            return False
        self._redo.append(Snapshot(self.surface))
        self.surface = self._undo.pop().surface
        self.modified = True
        return True

    def redo(self):
        if not self._redo:
            return False
        self._undo.append(Snapshot(self.surface))
        self.surface = self._redo.pop().surface
        self.modified = True
        return True

    def replace_surface(self, surface, undo=True):
        if undo:
            self.push_undo()
        self.surface = surface
        self.modified = True

    # --- files ------------------------------------------------------------
    @classmethod
    def open(cls, path):
        surface, fmt = imageops.load_image(path)
        doc = cls(1, 1)
        doc.surface = surface
        doc.path = os.path.abspath(path)
        doc.format = fmt
        doc.monochrome = fmt == "bmp1"
        doc._stat()
        return doc

    def save(self, path=None, fmt=None):
        path = os.path.abspath(path or self.path)
        fmt = fmt or imageops.format_for_extension(path) or self.format
        tmp = "%s.~paintbrush%d" % (path, os.getpid())
        try:
            imageops.save_image(self.surface, tmp, fmt, self.dpi)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        self.path = path
        self.format = fmt
        self.modified = False
        self._stat()

    def _stat(self):
        try:
            st = os.stat(self.path)
            self.file_size = st.st_size
            self.saved_time = st.st_mtime
        except OSError:
            self.file_size = None
            self.saved_time = time.time()
