#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
cargo build --release --locked --manifest-path transfer/Cargo.toml
mkdir -p libexec
install -m755 transfer/target/release/liquid-transfer libexec/liquid-transfer
