#!/usr/bin/env sh
# Build the inference program build/nvad. docs/testing.md describes the tests.
# The converted model in model/ is used; the original weights are not needed.
# To embed another model, set FIRERED_MODEL_DIR to the absolute path of its directory.
set -eu

ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"

if ! command -v cargo >/dev/null 2>&1; then
  echo "Rust is required: https://rustup.rs/" >&2
  exit 1
fi

cd "$ROOT_DIR"
cargo build --release --locked
mkdir -p build
# Remove the old file first: macOS can stop a program that was overwritten in place.
rm -f build/nvad
cp "${CARGO_TARGET_DIR:-target}/release/nvad" build/nvad
