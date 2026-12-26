#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
test -x libexec/liquid-transfer
test "$(cat libexec/liquid-transfer.rev)" = "$(git rev-parse HEAD)"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
git archive --prefix=liquid-glass-studio/ HEAD | tar -x -C "$tmp"
install -Dm755 libexec/liquid-transfer "$tmp/liquid-glass-studio/libexec/liquid-transfer"
install -Dm644 libexec/liquid-transfer.rev "$tmp/liquid-glass-studio/libexec/liquid-transfer.rev"
PYTHONPATH=sdk /usr/bin/python3 -B - "$tmp/liquid-glass-studio" <<'PYMANIFEST'
import json, sys
from pathlib import Path
from liquid_island.update_package import MANIFEST, inventory
root = Path(sys.argv[1])
(root / MANIFEST).write_text(json.dumps(inventory(root), sort_keys=True))
PYMANIFEST
tar -czf "dist/liquid-shell-$1.tar.gz" -C "$tmp" liquid-glass-studio
