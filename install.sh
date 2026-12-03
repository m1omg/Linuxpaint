#!/bin/sh
# Install Paintbrush for the current user (~/.local), or remove it with --uninstall.
set -e
APP_ID=io.github.paintbrush_linux.Paintbrush
HERE=$(dirname "$(readlink -f "$0")")
DATA=${XDG_DATA_HOME:-$HOME/.local/share}
BIN=$HOME/.local/bin
LIB=$DATA/paintbrush/app

if [ "$1" = "--uninstall" ]; then
    rm -rf "$LIB"
    rm -f "$BIN/paintbrush" "$DATA/applications/$APP_ID.desktop"
    for s in 16 24 32 48 64 128 256; do
        rm -f "$DATA/icons/hicolor/${s}x${s}/apps/$APP_ID.png"
    done
    command -v update-desktop-database >/dev/null && update-desktop-database "$DATA/applications" || true
    echo "Paintbrush removed."
    exit 0
fi

python3 -c "import gi, cairo, numpy, PIL; gi.require_version('Gtk', '3.0'); from gi.repository import Gtk" || {
    echo "Missing dependencies. On Debian/Ubuntu/Mint run:"
    echo "  sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 python3-numpy python3-pil"
    exit 1
}

mkdir -p "$LIB" "$BIN" "$DATA/applications"
rm -rf "$LIB/paintbrush"
cp -r "$HERE/paintbrush" "$LIB/"
find "$LIB" -name __pycache__ -type d -prune -exec rm -rf {} +

cat > "$BIN/paintbrush" <<LAUNCH
#!/bin/sh
PYTHONPATH="$LIB\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -m paintbrush "\$@"
LAUNCH
chmod +x "$BIN/paintbrush"

# An absolute icon path keeps menus that cached a failed theme lookup happy
sed -e "s|^Exec=.*|Exec=$BIN/paintbrush %F|" \
    -e "s|^Icon=.*|Icon=$DATA/icons/hicolor/256x256/apps/$APP_ID.png|" \
    "$HERE/$APP_ID.desktop" > "$DATA/applications/$APP_ID.desktop"

# Render the application icon at the usual sizes
PYTHONPATH="$LIB" python3 - "$DATA/icons/hicolor" "$APP_ID" <<'PY'
import os, sys
from paintbrush import icons
root, app_id = sys.argv[1], sys.argv[2]
for s in (16, 24, 32, 48, 64, 128, 256):
    d = os.path.join(root, "%dx%d" % (s, s), "apps")
    os.makedirs(d, exist_ok=True)
    icons.icon_surface("app", s).write_to_png(os.path.join(d, app_id + ".png"))
PY
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$DATA/icons/hicolor" || true
command -v update-desktop-database >/dev/null && update-desktop-database "$DATA/applications" || true
echo "Installed. Start it from the menu (Graphics > Paintbrush) or run: paintbrush [file]"
