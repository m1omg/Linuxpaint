"""Pixel-level helpers shared by the document, the tools and the dialogs.

Images are kept as cairo ARGB32 surfaces.  On little-endian hosts a pixel read
through a numpy uint32 view is 0xAARRGGBB.  The picture itself is always
opaque; only floating selections may carry alpha.
"""

import math
import struct

import cairo
import numpy as np
from PIL import Image

FORMAT = cairo.FORMAT_ARGB32
MAX_DIMENSION = 32000


# --- colours -----------------------------------------------------------------

def rgb_to_u32(rgb):
    r, g, b = rgb
    return np.uint32(0xFF000000 | (r << 16) | (g << 8) | b)


def u32_to_rgb(v):
    v = int(v)
    return ((v >> 16) & 255, (v >> 8) & 255, v & 255)


def rgb_float(rgb):
    return (rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0)


def rgb_hex(rgb):
    return "#%02x%02x%02x" % tuple(rgb)


# --- surfaces ----------------------------------------------------------------

def new_surface(width, height, rgb=None):
    surf = cairo.ImageSurface(FORMAT, max(1, int(width)), max(1, int(height)))
    if rgb is not None:
        cr = cairo.Context(surf)
        cr.set_source_rgb(*rgb_float(rgb))
        cr.paint()
    return surf


def array_view(surf):
    """uint32 (h, w) view onto the surface memory.  Call surf.flush() first
    and surf.mark_dirty() after writing."""
    w, h, stride = surf.get_width(), surf.get_height(), surf.get_stride()
    buf = np.ndarray(shape=(h, stride // 4), dtype=np.uint32, buffer=surf.get_data())
    return buf[:, :w]


def surface_from_array(arr):
    arr = np.ascontiguousarray(arr, dtype=np.uint32)
    h, w = arr.shape
    surf = cairo.ImageSurface(FORMAT, w, h)
    surf.flush()
    array_view(surf)[:, :] = arr
    surf.mark_dirty()
    return surf


def copy_surface(surf):
    surf.flush()
    return surface_from_array(array_view(surf).copy())


def crop_surface(surf, x, y, w, h, fill=None):
    """Copy of the (x, y, w, h) region; parts outside the source become
    `fill` (rgb) or transparent."""
    out = new_surface(w, h, fill)
    cr = cairo.Context(out)
    cr.set_operator(cairo.OPERATOR_SOURCE if fill is None else cairo.OPERATOR_OVER)
    cr.set_source_surface(surf, -x, -y)
    cr.rectangle(0, 0, w, h)
    cr.fill()
    return out


def surface_size(surf):
    return surf.get_width(), surf.get_height()


# --- conversions -------------------------------------------------------------

def to_pil(surf, keep_alpha=False):
    surf.flush()
    w, h = surface_size(surf)
    img = Image.frombuffer("RGBA", (w, h), bytes(surf.get_data()), "raw", "BGRA",
                           surf.get_stride(), 1)
    if keep_alpha:
        # cairo stores premultiplied alpha
        arr = np.asarray(img).astype(np.float32)
        a = arr[..., 3:4]
        with np.errstate(divide="ignore", invalid="ignore"):
            arr[..., :3] = np.where(a > 0, arr[..., :3] * 255.0 / a, 0)
        return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")
    return img.convert("RGB")


def from_pil(img, background=(255, 255, 255)):
    """Flatten a PIL image onto `background` and return an opaque surface."""
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        img = img.convert("RGBA")
        base = Image.new("RGBA", img.size, background + (255,))
        base.alpha_composite(img)
        img = base
    img = img.convert("RGBA")
    w, h = img.size
    surf = cairo.ImageSurface(FORMAT, w, h)
    stride = surf.get_stride()
    data = img.tobytes("raw", "BGRA", stride, 1) if stride != w * 4 else img.tobytes("raw", "BGRA")
    surf.flush()
    surf.get_data()[: len(data)] = data
    surf.mark_dirty()
    return surf


def from_pil_alpha(img):
    """Convert a PIL image keeping its alpha (premultiplied for cairo)."""
    img = img.convert("RGBA")
    arr = np.asarray(img).astype(np.uint32)
    a = arr[..., 3]
    r = arr[..., 0] * a // 255
    g = arr[..., 1] * a // 255
    b = arr[..., 2] * a // 255
    return surface_from_array((a << 24) | (r << 16) | (g << 8) | b)


# --- file IO -----------------------------------------------------------------

# (label, key, extensions)
SAVE_FORMATS = [
    ("PNG (*.png)", "png", ["png"]),
    ("JPEG (*.jpg;*.jpeg;*.jpe;*.jfif)", "jpeg", ["jpg", "jpeg", "jpe", "jfif"]),
    ("24-bit Bitmap (*.bmp;*.dib)", "bmp24", ["bmp", "dib"]),
    ("256 Color Bitmap (*.bmp;*.dib)", "bmp8", ["bmp", "dib"]),
    ("16 Color Bitmap (*.bmp;*.dib)", "bmp4", ["bmp", "dib"]),
    ("Monochrome Bitmap (*.bmp;*.dib)", "bmp1", ["bmp", "dib"]),
    ("GIF (*.gif)", "gif", ["gif"]),
    ("TIFF (*.tif;*.tiff)", "tiff", ["tif", "tiff"]),
    ("WebP (*.webp)", "webp", ["webp"]),
]

OPEN_EXTENSIONS = ["bmp", "dib", "jpg", "jpeg", "jpe", "jfif", "gif", "tif", "tiff",
                   "png", "ico", "webp", "tga", "pcx", "ppm", "pgm", "pbm", "xbm", "xpm"]

LOSSY_FORMATS = {"jpeg", "bmp8", "bmp4", "bmp1", "gif"}


def format_for_extension(path):
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    for _label, key, exts in SAVE_FORMATS:
        if ext in exts:
            return key
    return None


def load_image(path):
    """Return (surface, format_key) for the first frame of an image file."""
    with Image.open(path) as img:
        img.seek(0)
        img.load()
        fmt = (img.format or "").upper()
        key = {"PNG": "png", "JPEG": "jpeg", "GIF": "gif", "TIFF": "tiff",
               "WEBP": "webp"}.get(fmt)
        if fmt in ("BMP", "DIB"):
            bits = img.info.get("bits") or {"1": 1, "P": 8, "L": 8}.get(img.mode, 24)
            key = {1: "bmp1", 4: "bmp4", 8: "bmp8"}.get(bits, "bmp24")
        surf = from_pil(img)
    if surf.get_width() > MAX_DIMENSION or surf.get_height() > MAX_DIMENSION:
        raise ValueError("picture is too large")
    return surf, key or "png"


VGA16 = [(0, 0, 0), (128, 0, 0), (0, 128, 0), (128, 128, 0), (0, 0, 128), (128, 0, 128),
         (0, 128, 128), (192, 192, 192), (128, 128, 128), (255, 0, 0), (0, 255, 0),
         (255, 255, 0), (0, 0, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255)]


def _quantize(img, fmt):
    """Reduce an RGB PIL image to the palette implied by a BMP format key.
    Returns (indices ndarray uint8, palette list of rgb)."""
    if fmt == "bmp1":
        mono = img.convert("1")
        idx = (np.asarray(mono, dtype=np.uint8) > 0).astype(np.uint8)
        return idx, [(0, 0, 0), (255, 255, 255)]
    if fmt == "bmp4":
        pal = Image.new("P", (1, 1))
        flat = [c for rgb in VGA16 for c in rgb]
        pal.putpalette(flat + [0] * (768 - len(flat)))
        q = img.quantize(palette=pal, dither=Image.Dither.FLOYDSTEINBERG)
        return np.asarray(q, dtype=np.uint8), list(VGA16)
    q = img.quantize(colors=256, method=Image.Quantize.MEDIANCUT,
                     dither=Image.Dither.FLOYDSTEINBERG)
    raw = q.getpalette() or []
    palette = [tuple(raw[i:i + 3]) for i in range(0, len(raw), 3)][:256]
    return np.asarray(q, dtype=np.uint8), palette


def write_bmp(img, path, fmt, dpi=96):
    """Write an uncompressed Windows BMP at 1, 4, 8 or 24 bits per pixel."""
    img = img.convert("RGB")
    w, h = img.size
    ppm = int(round(dpi / 0.0254))
    if fmt == "bmp24":
        bits, palette = 24, []
        rows = np.asarray(img, dtype=np.uint8)[:, :, ::-1]  # BGR
        row_bytes = [r.tobytes() for r in rows]
    else:
        bits = {"bmp1": 1, "bmp4": 4, "bmp8": 8}[fmt]
        idx, palette = _quantize(img, fmt)
        palette = palette + [(0, 0, 0)] * ((1 << bits) - len(palette))
        row_bytes = []
        for r in idx:
            if bits == 8:
                row_bytes.append(r.tobytes())
            elif bits == 4:
                r = np.append(r, 0) if len(r) % 2 else r
                row_bytes.append(((r[0::2] << 4) | r[1::2]).astype(np.uint8).tobytes())
            else:
                row_bytes.append(np.packbits(r.astype(np.uint8)).tobytes())
    stride = ((w * bits + 31) // 32) * 4
    pixels = b"".join(rb.ljust(stride, b"\0") for rb in reversed(row_bytes))
    pal_bytes = b"".join(struct.pack("<BBBB", b, g, r, 0) for r, g, b in palette)
    offset = 14 + 40 + len(pal_bytes)
    header = struct.pack("<2sIHHI", b"BM", offset + len(pixels), 0, 0, offset)
    info = struct.pack("<IiiHHIIiiII", 40, w, h, 1, bits, 0, len(pixels), ppm, ppm,
                       len(palette), 0)
    with open(path, "wb") as f:
        f.write(header + info + pal_bytes + pixels)


def save_image(surf, path, fmt, dpi=96):
    img = to_pil(surf)
    if fmt.startswith("bmp"):
        write_bmp(img, path, fmt, dpi)
    elif fmt == "jpeg":
        img.save(path, "JPEG", quality=92, dpi=(dpi, dpi))
    elif fmt == "gif":
        img.quantize(colors=256, method=Image.Quantize.MEDIANCUT).save(path, "GIF")
    elif fmt == "tiff":
        img.save(path, "TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
    elif fmt == "webp":
        img.save(path, "WEBP", lossless=True)
    else:
        img.save(path, "PNG", dpi=(dpi, dpi), optimize=False)


# --- painting operations -----------------------------------------------------

def flood_fill(surf, x, y, rgb):
    """Exact-match 4-connected scanline fill.  Returns the dirty rectangle
    (x, y, w, h) or None when nothing changed."""
    surf.flush()
    arr = array_view(surf)
    h, w = arr.shape
    if not (0 <= x < w and 0 <= y < h):
        return None
    new = rgb_to_u32(rgb)
    target = arr[y, x]
    if target == new:
        return None
    todo = arr == target
    filled = np.zeros((h, w), dtype=bool)
    stack = [(x, y)]
    min_x, min_y, max_x, max_y = x, y, x, y
    while stack:
        sx, sy = stack.pop()
        row = todo[sy]
        if not row[sx]:
            continue
        # extend left and right from the seed
        left = row[sx::-1]
        stop = np.argmin(left) if not left.all() else len(left)
        l = sx - stop + 1
        right = row[sx:]
        stop = np.argmin(right) if not right.all() else len(right)
        r = sx + stop - 1
        row[l:r + 1] = False
        filled[sy, l:r + 1] = True
        min_x, max_x = min(min_x, l), max(max_x, r)
        min_y, max_y = min(min_y, sy), max(max_y, sy)
        for ny in (sy - 1, sy + 1):
            if 0 <= ny < h:
                seg = todo[ny, l:r + 1]
                if not seg.any():
                    continue
                # push the first pixel of every run of fillable pixels
                edges = np.flatnonzero(np.diff(np.concatenate(([False], seg)).astype(np.int8)) == 1)
                stack.extend((l + int(e), ny) for e in edges)
    arr[filled] = new
    surf.mark_dirty()
    return (min_x, min_y, max_x - min_x + 1, max_y - min_y + 1)


def flip_horizontal(surf):
    surf.flush()
    return surface_from_array(array_view(surf)[:, ::-1])


def flip_vertical(surf):
    surf.flush()
    return surface_from_array(array_view(surf)[::-1, :])


def rotate(surf, degrees):
    """Rotate clockwise by 90, 180 or 270 degrees."""
    surf.flush()
    k = {90: -1, 180: 2, 270: 1}[degrees % 360]
    return surface_from_array(np.rot90(array_view(surf), k))


def scale_surface(surf, w, h, smooth=True):
    w, h = max(1, int(round(w))), max(1, int(round(h)))
    sw, sh = surface_size(surf)
    out = cairo.ImageSurface(FORMAT, w, h)
    cr = cairo.Context(out)
    cr.scale(w / sw, h / sh)
    cr.set_source_surface(surf, 0, 0)
    pat = cr.get_source()
    pat.set_filter(cairo.FILTER_GOOD if smooth else cairo.FILTER_NEAREST)
    pat.set_extend(cairo.EXTEND_PAD)
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.rectangle(0, 0, sw, sh)
    cr.fill()
    return out


def skew_surface(surf, deg_x, deg_y, fill=None):
    """Skew horizontally then vertically.  The result grows to hold the
    sheared picture; uncovered area becomes `fill` (rgb) or transparent."""
    tx = math.tan(math.radians(deg_x))
    ty = math.tan(math.radians(deg_y))
    sw, sh = surface_size(surf)
    # x' = x + tx*y ; y' = y + ty*x'
    mtx = cairo.Matrix(1, ty, tx, 1 + tx * ty, 0, 0)
    corners = [mtx.transform_point(px, py) for px, py in ((0, 0), (sw, 0), (0, sh), (sw, sh))]
    xs = [c[0] for c in corners]
    ys = [c[1] for c in corners]
    min_x, min_y = math.floor(min(xs)), math.floor(min(ys))
    w = int(math.ceil(max(xs)) - min_x)
    h = int(math.ceil(max(ys)) - min_y)
    if w > MAX_DIMENSION or h > MAX_DIMENSION:
        raise ValueError("picture would be too large")
    out = new_surface(w, h, fill)
    cr = cairo.Context(out)
    cr.translate(-min_x, -min_y)
    cr.transform(mtx)
    cr.set_source_surface(surf, 0, 0)
    cr.get_source().set_filter(cairo.FILTER_GOOD)
    cr.rectangle(0, 0, sw, sh)
    cr.fill()
    return out


def invert_colors(surf, mask=None):
    surf.flush()
    arr = array_view(surf)
    alpha = arr & np.uint32(0xFF000000)
    # premultiplied: inverted channel = alpha - channel
    a = (arr >> 24) & 255
    inv = (((a - ((arr >> 16) & 255)) << 16) | ((a - ((arr >> 8) & 255)) << 8)
           | (a - (arr & 255))) & np.uint32(0xFFFFFF)
    result = alpha | inv
    if mask is None:
        arr[:, :] = result
    else:
        arr[mask] = result[mask]
    surf.mark_dirty()


def to_black_and_white(surf):
    img = to_pil(surf).convert("L").point(lambda v: 255 if v >= 128 else 0)
    return from_pil(img)


def replace_color(surf, rect, old_rgb, new_rgb):
    """Replace pixels equal to old_rgb inside rect with new_rgb (colour eraser)."""
    x, y, w, h = clip_rect(rect, surf.get_width(), surf.get_height())
    if w <= 0 or h <= 0:
        return False
    surf.flush()
    region = array_view(surf)[y:y + h, x:x + w]
    hit = region == rgb_to_u32(old_rgb)
    if not hit.any():
        return False
    region[hit] = rgb_to_u32(new_rgb)
    surf.mark_dirty()
    return True


def knock_out(surf, rgb):
    """Make every pixel equal to rgb fully transparent (transparent selection)."""
    out = copy_surface(surf)
    arr = array_view(out)
    arr[arr == rgb_to_u32(rgb)] = 0
    out.mark_dirty()
    return out


def mask_surface(mask):
    """A8 surface from a boolean (h, w) array."""
    h, w = mask.shape
    surf = cairo.ImageSurface(cairo.FORMAT_A8, w, h)
    stride = surf.get_stride()
    buf = np.ndarray(shape=(h, stride), dtype=np.uint8, buffer=surf.get_data())
    surf.flush()
    buf[:, :w] = np.where(mask, 255, 0).astype(np.uint8)
    surf.mark_dirty()
    return surf


def polygon_mask(points, w, h, offset=(0, 0)):
    """Rasterise a closed polygon (aliased) into a boolean (h, w) mask."""
    surf = cairo.ImageSurface(cairo.FORMAT_A8, w, h)
    cr = cairo.Context(surf)
    cr.set_antialias(cairo.ANTIALIAS_NONE)
    ox, oy = offset
    for i, (px, py) in enumerate(points):
        (cr.line_to if i else cr.move_to)(px - ox + 0.5, py - oy + 0.5)
    cr.close_path()
    cr.set_line_width(1)
    cr.fill_preserve()
    cr.stroke()
    surf.flush()
    stride = surf.get_stride()
    buf = np.ndarray(shape=(h, stride), dtype=np.uint8, buffer=surf.get_data())
    return buf[:, :w] > 127


def apply_mask(surf, mask):
    """Zero every pixel outside the boolean mask (in place)."""
    surf.flush()
    arr = array_view(surf)
    arr[~mask] = 0
    surf.mark_dirty()


def clip_rect(rect, w, h):
    x, y, rw, rh = rect
    x0, y0 = max(0, int(x)), max(0, int(y))
    x1, y1 = min(w, int(x + rw)), min(h, int(y + rh))
    return x0, y0, max(0, x1 - x0), max(0, y1 - y0)


def bresenham(x0, y0, x1, y1):
    """Integer points on the line from (x0, y0) to (x1, y1) inclusive."""
    x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    pts = []
    while True:
        pts.append((x0, y0))
        if x0 == x1 and y0 == y1:
            return pts
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy
