#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export LIQUID_TRANSFER_BUILD_SHA="$(git rev-parse HEAD 2>/dev/null || printf unknown)"
cargo build --release --locked --manifest-path transfer/Cargo.toml
mkdir -p libexec
tmp=$(mktemp libexec/.liquid-transfer.XXXXXX)
trap 'rm -f "$tmp"' EXIT
install -m755 transfer/target/release/liquid-transfer "$tmp"
mv -fT "$tmp" libexec/liquid-transfer
printf '%s\n' "$LIQUID_TRANSFER_BUILD_SHA" > libexec/liquid-transfer.rev
