#!/usr/bin/env bash
set -euo pipefail

EXT_UUID="liquid-glass-studio@lbg2002.github.io"
APP_ID="io.github.lbg2002.LiquidGlassStudio"

EXT_DEST="${HOME}/.local/share/gnome-shell/extensions/${EXT_UUID}"
BIN_DEST="${HOME}/.local/bin/liquid-glass-studio"
BIN_SHELL_DEST="${HOME}/.local/bin/liquid-shell"
ICON_DEST="${HOME}/.local/share/icons/hicolor/scalable/apps/${APP_ID}.svg"
DESKTOP_DEST="${HOME}/.local/share/applications/${APP_ID}.desktop"

if command -v gnome-extensions >/dev/null 2>&1; then
    gnome-extensions disable "${EXT_UUID}" >/dev/null 2>&1 || true
fi

rm -f "${EXT_DEST}" "${BIN_DEST}" "${BIN_SHELL_DEST}" "${ICON_DEST}" "${DESKTOP_DEST}"
rm -f "${HOME}/.local/bin/liquid-agent" "${HOME}/.local/bin/liquid-ctl" "${HOME}/.local/bin/liquid-drop-hub"
# Preserve user configuration and grants; revoke explicitly before uninstalling if desired.

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${HOME}/.local/share/applications" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "${HOME}/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "已卸载 Liquid Shell 本地安装文件。"
