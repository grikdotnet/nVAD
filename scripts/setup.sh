#!/usr/bin/env sh
# Build the inference program and run the tests. The acceptance test compares
# the segments of sample/prepared.wav with sample/manifest.json; it is skipped
# when the sample is missing (scripts/fetch_sample.sh downloads it).
# The converted model in model/ is used; the original weights are not needed.
# To embed another model, set FIRERED_MODEL_DIR to the absolute path of its directory.
set -eu

ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
PYTHON_BIN="${PYTHON:-python3}"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Python 3 is required (set PYTHON to choose the interpreter)" >&2
  exit 1
fi
if ! command -v cargo >/dev/null 2>&1; then
  echo "Rust is required: https://rustup.rs/" >&2
  exit 1
fi

cd "$ROOT_DIR"
cargo test --locked
cargo build --release --locked
mkdir -p build
# Remove the old file first: macOS can stop a program that was overwritten in place.
rm -f build/nvad
cp "${CARGO_TARGET_DIR:-target}/release/nvad" build/nvad

"$PYTHON_BIN" -m unittest discover -s tests -v
if [ ! -f sample/prepared.wav ] || [ ! -f sample/manifest.json ]; then
  echo "The acceptance test was skipped: sample/ is missing. Run scripts/fetch_sample.sh to download it."
fi
