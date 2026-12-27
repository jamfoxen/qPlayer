#!/bin/sh
# Installs qPlayer (command: qcut) to ~/.local/bin and adds a "Quick Edit" entry to Dolphin's right-click menu.
set -e
cd "$(dirname "$0")"

BIN="$HOME/.local/bin/qcut"
LIB="$HOME/.local/share/qplayer"
MENU="$HOME/.local/share/kio/servicemenus/qcut.desktop"
APP="$HOME/.local/share/applications/dev.qcut.QuickCut.desktop"
ICON="$HOME/.local/share/icons/hicolor/scalable/apps/dev.qcut.QuickCut.svg"

# window toolkit and video output
if ! python3 -c "import PySide6.QtQuick" 2>/dev/null || ! gst-inspect-1.0 --exists qml6glsink; then
    echo "Installing PySide6 and the GStreamer Qt 6 video sink (needs sudo)…"
    sudo dnf install -y python3-pyside6 gstreamer1-plugins-good-qt6
fi

mkdir -p "$LIB" "$(dirname "$BIN")" "$(dirname "$MENU")" "$(dirname "$APP")" "$(dirname "$ICON")"
install -m 755 qcut.py "$LIB/qcut.py"
install -m 644 qplayer.qml qplayer.svg "$LIB"
ln -sf "$LIB/qcut.py" "$BIN"
install -m 644 qplayer.svg "$ICON"

cat > "$MENU" <<EOF
[Desktop Entry]
Type=Service
MimeType=video/*;audio/*;
Actions=qcut
X-KDE-Priority=TopLevel

[Desktop Action qcut]
Name=Quick Edit (Trim / Convert)
Icon=dev.qcut.QuickCut
Exec=$BIN --edit %f
EOF
chmod 755 "$MENU"

sed "s|^Exec=.*|Exec=$BIN %f|" flatpak/dev.qcut.QuickCut.desktop > "$APP"

command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
echo "Installed. Open files with qPlayer, or right-click a video in Dolphin → Quick Edit (Trim / Convert)."
