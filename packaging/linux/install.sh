#!/usr/bin/env bash
# Installs KLang aaRS Screen for the current user (no root needed): the program goes to ~/.local/opt/klang-aars-screen, the command `klang-aars-screen` to ~/.local/bin, and an
# entry to the application menu. Run it from the unpacked folder:   ./install.sh        and to remove it again:   ./install.sh --uninstall
# Your settings, data and job folders (~/.local/share/KLang aaRS Screen and the data folder you chose) are never touched.
set -euo pipefail

NAME="klang-aars-screen"
PREFIX="${XDG_DATA_HOME:-$HOME/.local/share}"
APPDIR="$HOME/.local/opt/$NAME"
BINDIR="$HOME/.local/bin"
DESKTOP="$PREFIX/applications/$NAME.desktop"
ICON="$PREFIX/icons/hicolor/512x512/apps/$NAME.png"

refresh() {
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$PREFIX/applications" >/dev/null 2>&1 || true
  command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t "$PREFIX/icons/hicolor" >/dev/null 2>&1 || true
}

if [ "${1:-}" = "--uninstall" ]; then
  rm -rf "$APPDIR" "$BINDIR/$NAME" "$DESKTOP" "$ICON"
  refresh
  echo "Removed $NAME (your settings and data were left alone)."
  exit 0
fi

HERE="$(cd "$(dirname "$0")" && pwd)"
[ -x "$HERE/$NAME/$NAME" ] || { echo "Run this from the unpacked folder: $NAME/$NAME is not next to install.sh"; exit 1; }

mkdir -p "$APPDIR" "$BINDIR" "$PREFIX/applications" "$(dirname "$ICON")"
rm -rf "$APPDIR"/*
cp -a "$HERE/$NAME/." "$APPDIR/"
ln -sf "$APPDIR/$NAME" "$BINDIR/$NAME"
cp "$HERE/icon.png" "$ICON"
# the app opens in the browser and the terminal it runs in is its log: closing the terminal stops it (Terminal=true)
sed -e "s|@EXEC@|$APPDIR/$NAME|" -e "s|@ICON@|$ICON|" "$HERE/$NAME.desktop" > "$DESKTOP"
chmod +x "$DESKTOP"
refresh

echo "Installed. Start it from the application menu (KLang aaRS Screen) or with:  $NAME"
case ":$PATH:" in *":$BINDIR:"*) ;; *) echo "Note: $BINDIR is not in your PATH; the application menu entry works anyway." ;; esac
