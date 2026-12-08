#!/usr/bin/env python3
"""Convert the released non-streaming FireRedVAD checkpoint to NCNN."""

import argparse
import math
from pathlib import Path
import shutil
import subprocess
import sys

import kaldiio
import numpy as np
import torch
import torch.nn as nn


from firered_vad_ncnn.fireredvad.detect_model import DetectModel


ROOT = Path(__file__).resolve().parents[1]
MODEL_FILES = (
    "firered_vad_non_stream.ncnn.param",
    "firered_vad_non_stream.ncnn.bin",
    "cmvn_means.bin",
    "cmvn_istd.bin",
)


class NonStreamingVad(nn.Module):
    def __init__(self, model_dir):
        super().__init__()
        self.model = DetectModel.from_pretrained(str(model_dir))
        self.model.eval()

    def forward(self, features):
        probabilities, _ = self.model(features, caches=None)
        return probabilities


def export_cmvn(cmvn_path, output_dir):
    stats = kaldiio.load_mat(str(cmvn_path))
    if stats.shape[0] != 2:
        raise ValueError("expected a two-row Kaldi CMVN matrix")
    dimension = stats.shape[-1] - 1
    count = stats[0, dimension]
    if count < 1:
        raise ValueError("invalid CMVN sample count")
    means = np.empty(dimension, dtype=np.float32)
    inverse_std = np.empty(dimension, dtype=np.float32)
    for index in range(dimension):
        mean = stats[0, index] / count
        variance = max(float(stats[1, index] / count - mean * mean), 1e-20)
        means[index] = mean
        inverse_std[index] = 1.0 / math.sqrt(variance)
    means.tofile(str(output_dir / "cmvn_means.bin"))
    inverse_std.tofile(str(output_dir / "cmvn_istd.bin"))


def convert(model_dir, output_dir, work_dir, fp16=False):
    checkpoint = model_dir / "model.pth.tar"
    cmvn = model_dir / "cmvn.ark"
    for required in (checkpoint, cmvn):
        if not required.is_file():
            raise FileNotFoundError(required)

    pnnx = shutil.which("pnnx")
    if pnnx is None:
        candidate = Path(sys.executable).with_name("pnnx")
        if candidate.is_file():
            pnnx = str(candidate)
        else:
            raise RuntimeError("pnnx is not on PATH or beside the active Python executable")

    output_dir.mkdir(parents=True, exist_ok=True)
    if work_dir.exists():
        shutil.rmtree(str(work_dir))
    work_dir.mkdir(parents=True)
    model = NonStreamingVad(model_dir)
    dummy = torch.randn(1, 100, 80)
    with torch.no_grad():
        output = model(dummy)
    if tuple(output.shape) != (1, 100, 1):
        raise RuntimeError("unexpected model output shape: {}".format(tuple(output.shape)))

    onnx_path = work_dir / "firered_vad_non_stream.onnx"
    torch.onnx.export(
        model,
        (dummy,),
        str(onnx_path),
        input_names=["feat"],
        output_names=["probs"],
        opset_version=11,
        do_constant_folding=True,
        dynamic_axes={"feat": {1: "time"}, "probs": {1: "time"}},
        dynamo=False,
    )

    command = [
        pnnx,
        str(onnx_path),
        "inputshape=[1,100,80]",
        "inputname=feat",
        "outputname=probs",
        "fp16={}".format(1 if fp16 else 0),
    ]
    subprocess.run(command, cwd=str(work_dir), check=True)
    export_cmvn(cmvn, work_dir)

    expected = [work_dir / name for name in MODEL_FILES]
    missing = [str(path) for path in expected if not path.is_file() or path.stat().st_size == 0]
    if missing:
        raise RuntimeError("conversion did not produce: {}".format(", ".join(missing)))
    for path in expected:
        shutil.copyfile(str(path), str(output_dir / path.name))
    print("Converted non-streaming FireRedVAD to {}".format(output_dir))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", type=Path, default=ROOT / "model" / "pytorch" / "VAD",
                        help="directory with the original model.pth.tar and cmvn.ark")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "model",
                        help="directory for the NCNN model and CMVN files")
    parser.add_argument("--work-dir", type=Path, default=ROOT / "build" / "convert",
                        help="directory for intermediate ONNX and PNNX files")
    parser.add_argument("--fp16", action="store_true", help="write fp16 NCNN weights instead of parity-oriented fp32")
    args = parser.parse_args()
    convert(args.model_dir.resolve(), args.output_dir.resolve(), args.work_dir.resolve(), fp16=args.fp16)


if __name__ == "__main__":
    main()
