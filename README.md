# FireRedVAD non-streaming NCNN

This project provides a Voice Activity Detection utility with FireRedVAD non-streaming model running with NCNN runtime.

Reason: FireRedVAD model is about 3 Mb, but it is published in PyTorch format. Pytorch runtime size is over 600 Mb. This solution ships the model with the NCNN runtime and application of 6.5 Mb.

The model weights are included in `model/`.

## One-command setup

Prerequisites: macOS or Linux, a C++ compiler, CMake 3.10+, Python 3.9+,
`curl`, and `unzip`. The runtime tools use only the Python standard library.

```sh
sh scripts/fetch_sample.sh
sh scripts/setup.sh
```

NCNN is downloaded and statically linked into the runtime engine.

`scripts/fetch_sample.sh` downloads a two-minute AMI recording
(`prepared.wav`) and its reference segmentation (`manifest.json`) from the
GitHub release `sample-v1` into `sample/` and checks SHA-256. The sample is not stored
in git.

`scripts/setup.sh` builds NCNN into `runtime/ncnn/` (once), builds the inference
program `build/firered_vad`, and runs the tests. Without the sample, the
acceptance test is skipped.

## Acceptance test

`tests/test_acceptance.py` runs `detect_speech` on `sample/prepared.wav` and
compares the segments with `sample/manifest.json`. The manifest is a padded,
merged segmentation envelope built from the AMI human annotation, not raw
frame-level VAD truth. The test therefore checks two views:

- planned segments: raw segments passed through the manifest's planner
  (30 s maximum, 2 s merge gap, 0.5 s padding), for overlap with the manifest;
- raw segments, for endpoint agreement.

The test passes when:

- precision >= 0.98, recall >= 0.85, and F1 >= 0.90;
- silence recall >= 0.50, which rejects an always-speech result;
- every manifest segment is covered by at least 0.70;
- no raw segment endpoint is farther than 1.5 seconds from its reference.

The current result: precision 0.9974, recall 0.9857, F1 0.9915, silence
recall 0.9193. Run the tests alone with:

```sh
python3 -m unittest discover -s tests -v
```

Set `PYTHON` environment variable to use another interpreter.

## Usage

### Inference program

```
build/firered_vad <model.param> <model.bin> <cmvn_means.bin> <cmvn_istd.bin> <wav_file> [--probabilities-only]
```

| Parameter | Description |
|---|---|
| `model.param` | NCNN model structure: `model/firered_vad_non_stream.ncnn.param` |
| `model.bin` | NCNN model weights: `model/firered_vad_non_stream.ncnn.bin` |
| `cmvn_means.bin` | CMVN means: `model/cmvn_means.bin` |
| `cmvn_istd.bin` | CMVN inverse standard deviations: `model/cmvn_istd.bin` |
| `wav_file` | Input audio: WAV, 16 kHz. Other sample rates print a warning. |
| `--probabilities-only` | Optional, 6th argument. Prints `<frame>\t<probability>` lines only. |

The program prints one line per 10 ms frame with the speech probability.
A frame with probability above 0.5 is marked `SPEECH`. The program does not
merge frames into segments; `firered_vad_ncnn.run` does that.

Default output:

```sh
build/firered_vad \
  model/firered_vad_non_stream.ncnn.param model/firered_vad_non_stream.ncnn.bin \
  model/cmvn_means.bin model/cmvn_istd.bin sample/prepared.wav
```

```
Frame    0: time=0.000s, confidence=0.0344543457, silence
Frame    1: time=0.010s, confidence=0.0266876221, silence
```

Probabilities only:

```sh
build/firered_vad \
  model/firered_vad_non_stream.ncnn.param model/firered_vad_non_stream.ncnn.bin \
  model/cmvn_means.bin model/cmvn_istd.bin sample/prepared.wav --probabilities-only
```

```
0	0.0344543457
1	0.0266876221
```

### Segmentation

`python3 -m firered_vad_ncnn.run` runs the inference program and applies
FireRedVAD's non-streaming post-processing. It prints one speech segment per
line: start and end in seconds, separated by a tab.

```
python3 -m firered_vad_ncnn.run <wav_file> [options]
```

| Parameter | Default | Description |
|---|---|---|
| `wav_file` | required | Input audio: WAV, 16 kHz, mono, 16-bit PCM |
| `--model-dir` | `model` | Directory with the four model files |
| `--executable` | `build/firered_vad` | Inference program |
| `--json` | off | Print JSON with the options and segments instead of text |

Segmentation options. The defaults are FireRedVAD's non-streaming defaults.
Durations are in seconds; one frame is 10 ms.

| Parameter | Default | Description |
|---|---|---|
| `--threshold` | `0.4` | Speech probability threshold, 0 to 1 |
| `--smooth-window` | `5` | Probability smoothing window, in frames |
| `--min-speech` | `0.2` | Drop speech shorter than this |
| `--min-silence` | `0.2` | A pause must last this long to end a segment |
| `--max-speech` | `20` | Split segments longer than this at the lowest probability |
| `--merge-silence` | `0` | Join segments separated by a shorter pause |
| `--padding` | `0` | Extend each segment by this on both sides |

Examples:

```sh
python3 -m firered_vad_ncnn.run sample/prepared.wav
```

```
0.240	3.330
4.340	6.580
7.940	8.500
```

```sh
python3 -m firered_vad_ncnn.run sample/prepared.wav --threshold 0.6 --padding 0.2 --merge-silence 0.5 --json
```

```
{
  "wav": "sample/prepared.wav",
  "options": {"threshold": 0.6, "smooth_window": 5, "min_speech": 0.2, "min_silence": 0.2, "max_speech": 20.0, "merge_silence": 0.5, "padding": 0.2},
  "segments": [
    [0.06, 3.5],
    [4.16, 6.75],
    ...
  ]
}
```

### Python library

`detect_speech` takes the same options as keyword arguments, with underscores
instead of dashes, and returns a list of `(start, end)` pairs in seconds.
The package uses only the Python standard library.

```python
from firered_vad_ncnn.run import detect_speech

segments = detect_speech("my.wav", padding=0.2, merge_silence=0.5)
```

`model_dir` and `executable` default to `model/` and `build/firered_vad` in
this repository.

## Building with existing NCNN

The root `CMakeLists.txt` may build with NCNN runtime provided instead of downloading and building one. It looks for NCNN in this order:

1. An `ncnn` CMake target that already exists, for example when a parent
   project adds NCNN with `add_subdirectory` or `FetchContent`:

   ```cmake
   add_subdirectory(third_party/ncnn)
   add_subdirectory(third_party/FireRedVAD)
   ```

2. An installed NCNN found with `find_package(ncnn CONFIG)`. Set `ncnn_DIR` to
   the directory with `ncnnConfig.cmake`, or `NCNN_ROOT` to the install prefix.
   The config file brings in NCNN's own dependencies, such as OpenMP or Vulkan.
3. The NCNN install in `runtime/ncnn/`, built by `scripts/build_ncnn.sh`.
4. An install prefix under `NCNN_ROOT` with `include/` and `lib/libncnn.*` but
   no CMake config files.

`scripts/setup.sh` runs `scripts/build_ncnn.sh` (NCNN `20261020`) only when
neither `NCNN_ROOT` nor `ncnn_DIR` is set and `runtime/ncnn/` is empty:

```sh
NCNN_ROOT=/path/to/ncnn/install sh scripts/setup.sh
```

The model uses the `Gemm` and `ConvolutionDepthWise1D` layers, so older NCNN
releases may fail to load it. NCNN `20260113` and `20261020` produce the same
result on the sample. To check another version, build against it and run the
acceptance test.

## NCNN model conversion (to reproduce)

```sh
sh scripts/convert_model.sh
```

That command downloads the FireRedVAD checkpoint from Hugging Face, installs dependencies, and gemerates files in NCNN format in `model/`.

## Models and data

- `model/`: the converted fp32 NCNN model
  (`firered_vad_non_stream.ncnn.param`, `.ncnn.bin`) and CMVN statistics
  (`cmvn_means.bin`, `cmvn_istd.bin`). `model/SOURCE.md` records the Hugging
  Face revision and checksums.
- `scripts/convert_model.sh` downloads `model/pytorch/`: the original weights.
- `scripts/fetch_sample.sh` downloads `sample/`: a two-minute excerpt of the AMI Meeting Corpus.

## License

This project is licensed under the Apache License 2.0; see `LICENSE`.
Third-party material keeps its own license; see `NOTICE`:

- FireRedVAD weights, model code and frontend: Apache-2.0, Copyright 2026
  Xiaohongshu (FireRedTeam); see `LICENSES/FireRedVAD-Apache-2.0.txt`.
- AMI Meeting Corpus excerpt (GitHub release `sample-v1`, downloaded to `sample/`):
  CC BY 4.0, AMI Consortium.
