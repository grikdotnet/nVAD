#!/usr/bin/env python3
"""Convert the released non-streaming FireRedVAD checkpoint to NNEF for tract."""

import argparse
import hashlib
import io
import math
from pathlib import Path
import shutil
import tarfile

import kaldiio
import numpy as np
import torch
import torch.nn as nn
import tract

from nvad.fireredvad.detect_model import DetectModel


ROOT = Path(__file__).resolve().parents[1]
MODEL_FILES = (
    "firered_vad_non_stream.nnef.tar",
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


def write_reproducible_tar(source_path, output_path):
    """Copy a tar file with a fixed entry order and without file times and owners."""
    with tarfile.open(str(source_path)) as source:
        contents = {entry.name: source.extractfile(entry).read() for entry in source if entry.isfile()}
    if "graph.nnef" not in contents:
        raise RuntimeError("the NNEF export has no graph.nnef")
    with tarfile.open(str(output_path), "w", format=tarfile.USTAR_FORMAT) as output:
        for name in sorted(contents, key=lambda name: (name != "graph.nnef", name)):
            entry = tarfile.TarInfo(name)
            entry.size = len(contents[name])
            entry.mode = 0o644
            output.addfile(entry, io.BytesIO(contents[name]))


def convert(model_dir, output_dir, work_dir):
    checkpoint = model_dir / "model.pth.tar"
    cmvn = model_dir / "cmvn.ark"
    for required in (checkpoint, cmvn):
        if not required.is_file():
            raise FileNotFoundError(required)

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

    raw_path = work_dir / "tract_export.nnef.tar"
    tract.nnef().write_model_to_tar(tract.onnx().load(str(onnx_path)).into_model(), str(raw_path))
    write_reproducible_tar(raw_path, work_dir / "firered_vad_non_stream.nnef.tar")
    export_cmvn(cmvn, work_dir)

    expected = [work_dir / name for name in MODEL_FILES]
    missing = [str(path) for path in expected if not path.is_file() or path.stat().st_size == 0]
    if missing:
        raise RuntimeError("conversion did not produce: {}".format(", ".join(missing)))
    for path in expected:
        shutil.copyfile(str(path), str(output_dir / path.name))
        print("{}  {}".format(hashlib.sha256(path.read_bytes()).hexdigest(), path.name))
    print("Converted non-streaming FireRedVAD to {}".format(output_dir))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", type=Path, default=ROOT / "model" / "pytorch" / "VAD",
                        help="directory with the original model.pth.tar and cmvn.ark")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "model",
                        help="directory for the NNEF model and CMVN files")
    parser.add_argument("--work-dir", type=Path, default=ROOT / "build" / "convert",
                        help="directory for intermediate ONNX and NNEF files")
    args = parser.parse_args()
    convert(args.model_dir.resolve(), args.output_dir.resolve(), args.work_dir.resolve())


if __name__ == "__main__":
    main()
