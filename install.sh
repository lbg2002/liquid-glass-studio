#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EXT_UUID="liquid-glass-studio@lbg2002.github.io"
APP_ID="io.github.lbg2002.LiquidGlassStudio"

EXT_DEST_DIR="${HOME}/.local/share/gnome-shell/extensions"
EXT_DEST="${EXT_DEST_DIR}/${EXT_UUID}"
BIN_DIR="${HOME}/.local/bin"
ICON_DIR="${HOME}/.local/share/icons/hicolor/scalable/apps"
APPS_DIR="${HOME}/.local/share/applications"

echo "[1/5] 编译 GSettings schema..."
glib-compile-schemas --strict "${ROOT_DIR}/extension/schemas"

echo "[2/5] 安装 GNOME Shell 扩展软链接..."
mkdir -p "${EXT_DEST_DIR}"
ln -sfn "${ROOT_DIR}/extension" "${EXT_DEST}"

echo "[3/5] 安装桌面管理器与控制命令行 (liquid-shell & liquid-ctl)..."
mkdir -p "${BIN_DIR}"
chmod +x "${ROOT_DIR}/bin/liquid-shell" "${ROOT_DIR}/bin/liquid-glass-studio" "${ROOT_DIR}/bin/liquid-ctl" "${ROOT_DIR}/app/drop_hub.py"
ln -sfn "${ROOT_DIR}/bin/liquid-shell" "${BIN_DIR}/liquid-shell"
ln -sfn "${ROOT_DIR}/bin/liquid-glass-studio" "${BIN_DIR}/liquid-glass-studio"
ln -sfn "${ROOT_DIR}/bin/liquid-ctl" "${BIN_DIR}/liquid-ctl"
chmod +x "${ROOT_DIR}/bin/liquid-agent"
ln -sfn "${ROOT_DIR}/bin/liquid-agent" "${BIN_DIR}/liquid-agent"
ln -sfn "${ROOT_DIR}/app/drop_hub.py" "${BIN_DIR}/liquid-drop-hub"

echo "[4/5] 安装应用图标..."
mkdir -p "${ICON_DIR}"
cp "${ROOT_DIR}/assets/${APP_ID}.svg" "${ICON_DIR}/${APP_ID}.svg"
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "${HOME}/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "[5/5] 安装桌面快捷方式 (.desktop)..."
mkdir -p "${APPS_DIR}"
cat > "${APPS_DIR}/${APP_ID}.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Liquid Shell
Name[zh_CN]=Liquid Shell 液态桌面
Comment=iOS 27 低功耗触碰即渲液态玻璃与实时灵动岛管理器
Exec=${BIN_DIR}/liquid-shell
Icon=${APP_ID}
Terminal=false
Categories=Settings;DesktopSettings;GTK;
StartupNotify=true
EOF

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${APPS_DIR}" >/dev/null 2>&1 || true
fi

echo "安装完成！桌面启动器：${BIN_DIR}/liquid-shell (兼容 ${BIN_DIR}/liquid-glass-studio)"
