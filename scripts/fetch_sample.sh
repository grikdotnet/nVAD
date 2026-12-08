#!/usr/bin/env sh
# Download the AMI sample (prepared.wav, manifest.json, source.json) from the
# GitHub release into sample/ and check SHA-256.
# The sample is not stored in git. License: CC BY 4.0, AMI Consortium.
set -eu

ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
SAMPLE_DIR="$ROOT_DIR/sample"
RELEASE_TAG="${SAMPLE_RELEASE_TAG:-sample-v1}"
BASE_URL="https://github.com/grikdotnet/FireRedVad/releases/download/$RELEASE_TAG"

mkdir -p "$SAMPLE_DIR"
download_checked() {
  name="$1"
  sha256="$2"
  target="$SAMPLE_DIR/$name"
  if [ ! -f "$target" ]; then
    curl -fL --retry 3 -o "$target.part" "$BASE_URL/$name"
    mv "$target.part" "$target"
  fi
  echo "$sha256  $target" | shasum -a 256 -c -
}
download_checked prepared.wav 312ed15cc214c65b302d17575cbb07594f45da9d281d8af980b7fe52ebf70d7b
download_checked manifest.json b03ab1d973015d83f96df10d4c793e1f2a6a0e894dad4aefc5348c9b64b9472e
download_checked source.json 9a1f66afda142c6d1151e2f87aaba462c6a177b7eb8912bc8ff250846583a7af
