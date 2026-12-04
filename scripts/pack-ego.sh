#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EXT_DIR="${ROOT_DIR}/extension"
OUT_DIR="${ROOT_DIR}/dist"
EXT_UUID="liquid-glass-studio@lbg2002.github.io"

mkdir -p "${OUT_DIR}"
glib-compile-schemas --strict "${EXT_DIR}/schemas"

gnome-extensions pack "${EXT_DIR}" \
    --force \
    --out-dir="${OUT_DIR}" \
    --extra-source=core \
    --extra-source=effects \
    --extra-source=island \
    --extra-source=shared \
    --schema="schemas/org.gnome.shell.extensions.liquid-glass-studio.gschema.xml"

ZIP_PATH="${OUT_DIR}/${EXT_UUID}.shell-extension.zip"
echo "已生成可上传 extensions.gnome.org 的扩展包："
echo "  ${ZIP_PATH}"
