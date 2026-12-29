#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -e .git ]]; then
    LIQUID_TRANSFER_BUILD_SHA="$(git rev-parse HEAD)"
else
    LIQUID_TRANSFER_BUILD_SHA=source
fi
export LIQUID_TRANSFER_BUILD_SHA
# GUI and login sessions may not source the user's Rust environment.
if ! command -v cargo >/dev/null 2>&1 && [[ -x "$HOME/.cargo/bin/cargo" ]]; then
    export PATH="$HOME/.cargo/bin:$PATH"
fi
cargo build --release --locked --manifest-path transfer/Cargo.toml
mkdir -p libexec
tmp=$(mktemp libexec/.liquid-transfer.XXXXXX)
trap 'rm -f "$tmp"' EXIT
install -m755 transfer/target/release/liquid-transfer "$tmp"
if [[ -e .git && "$(git rev-parse HEAD)" != "$LIQUID_TRANSFER_BUILD_SHA" ]]; then
    echo "Checkout changed during transfer build" >&2
    exit 1
fi
mv -fT "$tmp" libexec/liquid-transfer
tmp=$(mktemp libexec/.liquid-transfer.XXXXXX)
printf '%s\n' "$LIQUID_TRANSFER_BUILD_SHA" > "$tmp"
chmod 644 "$tmp"
mv -fT "$tmp" libexec/liquid-transfer.rev
