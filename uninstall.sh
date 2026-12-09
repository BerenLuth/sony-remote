#!/bin/sh
# Remove the `sony-remote` command and menu entry. Settings, the Import log and imported Shots are kept.
set -eu

DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
rm -f "$HOME/.local/bin/sony-remote" "$DATA/applications/sony-remote.desktop" "$DATA/icons/hicolor/scalable/apps/sony-remote.svg"
rm -rf "$DATA/sony-remote/app"
command -v update-desktop-database >/dev/null && update-desktop-database -q "$DATA/applications" 2>/dev/null || true

CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/sony-remote"
echo "Removed. Settings and the Import log are still in $CONFIG (delete that folder to remove them too)."
