#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
test -x libexec/liquid-transfer
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
git archive --prefix=liquid-glass-studio/ HEAD | tar -x -C "$tmp"
install -Dm755 libexec/liquid-transfer "$tmp/liquid-glass-studio/libexec/liquid-transfer"
tar -czf "dist/liquid-shell-$1.tar.gz" -C "$tmp" liquid-glass-studio
