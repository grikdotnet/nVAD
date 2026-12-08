#!/usr/bin/env sh
# Optional: regenerate the NCNN model in model/ from the original FireRedVAD weights.
# Downloads the pinned VAD checkpoint from Hugging Face, checks SHA-256,
# installs the converter dependencies into .venv, and runs the conversion.
set -eu

ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
VENV_DIR="$ROOT_DIR/.venv"
UV_CACHE_DIR="$ROOT_DIR/.uv-cache"
export UV_CACHE_DIR

if ! command -v uv >/dev/null 2>&1; then
  echo "uv is required: https://docs.astral.sh/uv/" >&2
  exit 1
fi

# The original weights are not stored in git: download the pinned revision.
HF_REVISION="7990aaccc6b7aec1e527743bd30201f2c4a03b8c"
MODEL_DIR="$ROOT_DIR/model/pytorch/VAD"
mkdir -p "$MODEL_DIR"
download_checked() {
  name="$1"
  sha256="$2"
  target="$MODEL_DIR/$name"
  if [ ! -f "$target" ]; then
    curl -fL --retry 3 -o "$target.part" \
      "https://huggingface.co/FireRedTeam/FireRedVAD/resolve/$HF_REVISION/VAD/$name"
    mv "$target.part" "$target"
  fi
  echo "$sha256  $target" | shasum -a 256 -c -
}
download_checked model.pth.tar 63f4fb1b00a6b8607c118dd48efc18d5e40d67d99b7bf9aa7a8d61540cf23d71
download_checked cmvn.ark c87f6f13edf0f0ec7535ddfc9cc3387d9268cb234b70182d566c5e2edf3ca473

# The upstream converter needs Python 3.12; the macOS system Python is too old.
if command -v python3.12 >/dev/null 2>&1; then
  VENV_PYTHON="$(command -v python3.12)"
else
  VENV_PYTHON="3.12"
fi
uv venv --allow-existing --python "$VENV_PYTHON" "$VENV_DIR"
uv pip install --python "$VENV_DIR/bin/python" \
  "torch>=2.0" \
  "onnx>=1.14" \
  "kaldiio>=2.18" \
  "pnnx==20261020"

cd "$ROOT_DIR"
PATH="$VENV_DIR/bin:$PATH" "$VENV_DIR/bin/python" -m firered_vad_ncnn.convert_to_ncnn
