"""Procedural paper-grain textures used by the artistic brushes and by the
textured outline/fill styles of shapes."""

import functools

import cairo
import numpy as np


@functools.lru_cache(maxsize=None)
def _grain_surface(density, size, blur, seed):
    rng = np.random.default_rng(seed)
    noise = rng.random((size, size))
    if blur:
        # cheap separable box blur with wrap-around so the tile stays seamless
        for axis in (0, 1):
            noise = (noise + np.roll(noise, 1, axis) + np.roll(noise, -1, axis)) / 3.0
        noise = (noise - noise.min()) / max(1e-6, noise.max() - noise.min())
    alpha = np.where(noise < density, 255, 0).astype(np.uint8)
    surf = cairo.ImageSurface(cairo.FORMAT_A8, size, size)
    stride = surf.get_stride()
    buf = np.ndarray(shape=(size, stride), dtype=np.uint8, buffer=surf.get_data())
    surf.flush()
    buf[:, :size] = alpha
    surf.mark_dirty()
    return surf


def grain(density=0.55, size=128, blur=True, seed=7):
    """Repeating A8 mask pattern; `density` is the fraction of opaque texels."""
    pat = cairo.SurfacePattern(_grain_surface(round(density, 3), size, blur, seed))
    pat.set_extend(cairo.EXTEND_REPEAT)
    pat.set_filter(cairo.FILTER_NEAREST)
    return pat


def crayon():
    return grain(0.58, 128, True, 11)


def pencil():
    return grain(0.62, 96, False, 23)
