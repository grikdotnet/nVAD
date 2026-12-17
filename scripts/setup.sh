#!/usr/bin/env sh
# Build the inference program and run the tests. The acceptance test compares
# the segments of sample/prepared.wav with sample/manifest.json; it is skipped
# when the sample is missing (scripts/fetch_sample.sh downloads it).
# NCNN: set NCNN_ROOT (install prefix) or ncnn_DIR (directory with ncnnConfig.cmake)
# to use an existing NCNN; otherwise NCNN is built once into runtime/ncnn/.
# The converted model in model/ is used; the original weights are not needed.
set -eu

ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
PYTHON_BIN="${PYTHON:-python3}"
BUILD_DIR="$ROOT_DIR/build"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Python 3 is required (set PYTHON to choose the interpreter)" >&2
  exit 1
fi

CMAKE_NCNN_ARGS=""
if [ -n "${ncnn_DIR:-}" ]; then
  CMAKE_NCNN_ARGS="-Dncnn_DIR=$ncnn_DIR"
elif [ -n "${NCNN_ROOT:-}" ]; then
  CMAKE_NCNN_ARGS="-DNCNN_ROOT=$NCNN_ROOT"
elif [ ! -d "$ROOT_DIR/runtime/ncnn/lib" ]; then
  sh "$ROOT_DIR/scripts/build_ncnn.sh" "${NCNN_VERSION:-20261020}"
fi

cmake -S "$ROOT_DIR" -B "$BUILD_DIR" -DCMAKE_BUILD_TYPE=Release $CMAKE_NCNN_ARGS
cmake --build "$BUILD_DIR" -- -j"${JOBS:-$(getconf _NPROCESSORS_ONLN || echo 4)}"

ctest --test-dir "$BUILD_DIR" --output-on-failure

cd "$ROOT_DIR"
"$PYTHON_BIN" -m unittest discover -s tests -v
if [ ! -f sample/prepared.wav ] || [ ! -f sample/manifest.json ]; then
  echo "The acceptance test was skipped: sample/ is missing. Run scripts/fetch_sample.sh to download it."
fi
