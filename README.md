# Paintbrush for Linux

A native Linux painting program modelled on the Windows 10 (ribbon) edition of
Paint, written from scratch in Python with GTK 3, cairo, numpy and Pillow.

It is a clean-room reimplementation. The `mspaint.exe` in this folder
(version 10.0.19041) was only inspected to learn the feature set (its imports,
version info and the names of the settings it stores). No Microsoft code,
resources, text or artwork is included. All icons are drawn procedurally in
`paintbrush/icons.py`.

## Running

```sh
./paintbrush.sh [picture]          # run from this folder
./install.sh                       # install for your user (~/.local, menu entry, icon)
./install.sh --uninstall           # remove it again
```

Requirements: Python 3.9+, PyGObject with GTK 3, pycairo, numpy and Pillow.
On Debian, Ubuntu or Mint:
`sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 python3-numpy python3-pil`

## Features

- **File:** New, Open, Recent pictures, Save, Save as (PNG, JPEG, 24-bit /
  256-colour / 16-colour / monochrome BMP, GIF, TIFF, WebP), Print, Page setup,
  Print preview, Set as desktop background (Fill/Tile/Center on Cinnamon, GNOME
  and MATE), Properties, drag-and-drop to open, and a prompt for unsaved changes.
- **Clipboard:** Cut, Copy, Paste, Paste from file. Pasting an image that is
  larger than the picture offers to enlarge the picture.
- **Image:**
  - Rectangular and free-form selection, Select all, Invert selection, Delete,
    Transparent selection.
  - Move a selection, resize it with its handles, Ctrl+drag to duplicate,
    Shift+drag to smear, and arrow keys to nudge.
  - Crop, Resize and Skew, Rotate 90°/180°, Flip, Invert colours.
- **Tools:** Pencil (1–4 px), Fill with colour, Text, Eraser (right-drag
  replaces Color 1 with Color 2), Color picker, Magnifier.
- **Brushes:** Brush, two Calligraphy brushes, Airbrush, Oil brush, Crayon,
  Marker, Natural pencil, Watercolor.
- **Shapes:**
  - 23 shapes: line, curve, oval, rectangles, polygon, triangles, arrows,
    stars, callouts, heart, lightning.
  - Shift gives a perfect square or circle, or a 45° line.
  - A shape stays editable (move, resize, recolour, restyle) until you click
    away.
  - Outline and fill styles: none, solid, crayon, marker, natural pencil,
    watercolor.
- **Text:**
  - Text box with font, size, bold, italic, underline, strikethrough and an
    opaque or transparent background.
  - The box can be moved and resized.
  - Supports input methods, plus Ctrl+A/C/X/V inside the box.
- **Colors:** Color 1 and Color 2, a 20-colour palette, 10 custom slots,
  Edit colors. Right mouse button draws with Color 2.
- **View:** zoom from 12.5% to 800% (also Ctrl+wheel and the status-bar
  slider), rulers, gridlines (at 300% and above), status bar, full screen,
  thumbnail window.
- **Appearance (View tab):** Automatic, Light or Dark.
  - Automatic follows the desktop and switches live when the desktop does.
  - It goes dark if the desktop portal or GNOME's colour-scheme setting asks
    for dark, or if the desktop's GTK theme has a dark background. Paintbrush
    measures the background colour rather than trusting the theme's name.
  - Paintbrush draws with GTK's built-in Adwaita theme, or Adwaita dark, plus
    its own ribbon colours. That way the ribbon and menus stay readable
    whatever theme the desktop uses.
- **Canvas:** drag the handles at the right and bottom edges to resize the
  picture.
- **Narrow windows:** the window can be made narrow (to roughly 360 px with
  the default theme), for example to sit beside another window.
  - Ribbon groups that don't fit collapse into drop-down buttons, least-used
    first; the collapsed Colors button shows Color 1 and Color 2.
  - If even the collapsed groups don't fit, the tab scrolls sideways (the
    mouse wheel works too).
  - The status bar gives up its empty space first, then shortens its text.
- **Undo:** up to 50 steps.
- **Saved preferences:** in `~/.config/paintbrush/settings.json`.

### Keyboard shortcuts

| Keys | Action |
|---|---|
| Ctrl+N / Ctrl+O / Ctrl+S / F12 | New / Open / Save / Save as |
| Ctrl+P / Ctrl+E | Print / Properties |
| Ctrl+Z / Ctrl+Y | Undo / Redo |
| Ctrl+X / Ctrl+C / Ctrl+V | Cut / Copy / Paste |
| Ctrl+A / Delete | Select all / Delete selection |
| Ctrl+Shift+X / Ctrl+W | Crop / Resize and skew |
| Ctrl+Shift+I | Invert colours |
| Ctrl+PgUp / Ctrl+PgDn / Ctrl+0 | Zoom in / out / 100% |
| Ctrl+Plus / Ctrl+Minus | Bigger / smaller tool size |
| Ctrl+R / Ctrl+G / F11 | Rulers / Gridlines / Full screen |
| Ctrl+B / Ctrl+I / Ctrl+U | Bold / Italic / Underline (while typing) |
| Esc | Finish the current selection or text; cancel the current shape |

## Tests

```sh
python3 -m unittest discover -s tests
```

## Known limitations

- Font formatting applies to the whole text box, not to individual characters.
- There is no autosave or crash recovery, and no scanner or camera import.
- Printing, print preview and Set as desktop background have not been tested,
  because testing them would have meant using a real printer or changing the
  desktop.
