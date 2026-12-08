#!/usr/bin/env sh
# Download and build a static, CPU-only NCNN and install it into runtime/ncnn/.
# Usage: sh scripts/build_ncnn.sh [version]   (default: 20261020)
# The source archive and the intermediate build go to build/ncnn/.
set -eu

VER="${1:-20261020}"
ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
WORK_DIR="$ROOT_DIR/build/ncnn"
SRC_DIR="$WORK_DIR/ncnn-$VER"
ZIP="$WORK_DIR/ncnn-$VER.zip"
BUILD_DIR="$WORK_DIR/build-$VER"
INSTALL_PREFIX="$ROOT_DIR/runtime/ncnn"
URL="https://github.com/Tencent/ncnn/archive/refs/tags/$VER.zip"

case "$(uname -s)" in
  Darwin) OS_CMAKE_OPTS="-DCMAKE_OSX_DEPLOYMENT_TARGET=10.13" ;;
  *)      OS_CMAKE_OPTS="" ;;
esac

mkdir -p "$WORK_DIR"
if [ ! -d "$SRC_DIR" ]; then
  if [ ! -f "$ZIP" ]; then
    echo "[ncnn] Downloading $URL"
    curl -fL --retry 3 -o "$ZIP.part" "$URL"
    mv "$ZIP.part" "$ZIP"
  fi
  echo "[ncnn] Unzipping $ZIP"
  unzip -q -o "$ZIP" -d "$WORK_DIR"
fi

rm -rf "$BUILD_DIR" "$INSTALL_PREFIX"
cmake -S "$SRC_DIR" -B "$BUILD_DIR" \
  -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_SHARED_LIBS=OFF \
  -DNCNN_VULKAN=OFF \
  -DNCNN_PIXEL=ON \
  -DNCNN_BUILD_TOOLS=OFF \
  -DNCNN_BUILD_EXAMPLES=OFF \
  -DNCNN_BUILD_TESTS=OFF \
  -DNCNN_BUILD_BENCHMARK=OFF \
  -DNCNN_OPENMP=OFF \
  -DNCNN_BENCHMARK=OFF \
  -DNCNN_SSE2=OFF \
  -DNCNN_AVX2=OFF \
  ${OS_CMAKE_OPTS} \
  -DCMAKE_INSTALL_PREFIX="$INSTALL_PREFIX"

cmake --build "$BUILD_DIR" -- -j"${JOBS:-$(getconf _NPROCESSORS_ONLN || echo 4)}"
cmake --install "$BUILD_DIR"

echo "[ncnn] Installed NCNN $VER to $INSTALL_PREFIX"
