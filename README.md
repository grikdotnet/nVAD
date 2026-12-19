# FireRedVAD non-streaming NCNN

This project provides a Voice Activity Detection utility with FireRedVAD non-streaming model running with NCNN runtime.

Reason: FireRedVAD model is about 3 Mb, but it is published in PyTorch format. Pytorch runtime size is over 600 Mb. This solution ships the model with the NCNN runtime and application of 6.5 Mb.

The model weights are included in `model/`.

## One-command setup

Prerequisites: macOS or Linux, a C++ compiler, CMake 3.13+, Python 3.9+,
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
program `build/firered_vad` and the C++ unit tests, and runs all tests.
Without the sample, the acceptance test is skipped.

## Testing

See [docs/testing.md](docs/testing.md): C++ unit tests, Python unit tests,
integration and acceptance tests, and the sanitizer build with leak check.

## Usage

### Inference program

```
build/firered_vad <wav_file> [options]
```

The program is one binary: NCNN, the model and the CMVN statistics are inside
it, and it reads only the WAV file. Run `build/firered_vad --help` for this text:

```
Usage: firered_vad <wav_file> [options]

Arguments:
  wav_file                   16 kHz mono 16-bit PCM WAV
Options:
  --probabilities-only       print "<frame>\t<probability>" lines only
  --no-gain                  turn the gain off
  --target=DBFS              target level (default -23)
  --silence-threshold=DBFS   no gain below this level (default -70)
  --attack-ms=MS             gain decrease time (default 100)
  --release-ms=MS            gain increase time (default 500)
  --max-gain=DB              gain cap (default 30)
Example:
  firered_vad sample/prepared.wav --probabilities-only
```

| Parameter | Default | Description |
|---|---|---|
| `wav_file` | required | Input audio: WAV, 16 kHz; PCM 8/16/32-bit or float 32-bit; several channels are averaged to mono. Other sample rates print a warning. |
| `--probabilities-only` | off | Prints `<frame>\t<probability>` lines only. |
| `--no-gain` | gain on | Turns the gain off. Cannot be combined with the five settings below. |
| `--target=DBFS` | `-23` | Target frame level in dBFS (RMS), at most 0. |
| `--silence-threshold=DBFS` | `-70` | Frames below this level get no gain; must be below `--target`. |
| `--attack-ms=MS` | `100` | Time for the gain to decrease, greater than 0. |
| `--release-ms=MS` | `500` | Time for the gain to increase, greater than 0. |
| `--max-gain=DB` | `30` | Largest gain in dB, at least 0. |

A setting takes its value after `=` or in the next argument (`--max-gain 20`).
Options may follow the WAV path in any order. An unknown or repeated option, a
missing or invalid value, or a second positional argument prints an error and
the help, and the program exits with status 1.

The gain is on by default. It raises quiet input toward the target level
(it never lowers loud input) by adding a gain per 10 ms frame to the features;
the WAV is not changed. Use `--no-gain` for the plain model output.

The program prints one line per 10 ms frame with the speech probability.
A frame with probability above 0.5 is marked `SPEECH`. The program does not
merge frames into segments; `firered_vad_ncnn.run` does that.

The model is embedded when the program is built. To use another model, put
the four files with the same names as in `model/` into a directory and
configure with `-DFIRERED_MODEL_DIR=<dir>`.

Default output:

```sh
build/firered_vad sample/prepared.wav
```

```
Frame    0: time=0.000s, confidence=0.00465393066, silence
Frame    1: time=0.010s, confidence=0.0037727356, silence
```

Probabilities only:

```sh
build/firered_vad sample/prepared.wav --probabilities-only
```

```
0	0.00465393066
1	0.0037727356
```

Without the gain:

```sh
build/firered_vad sample/prepared.wav --probabilities-only --no-gain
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
| `--executable` | `build/firered_vad` | Inference program |
| `--gain` / `--no-gain` | gain on | Raise the level of quiet input (passed to the program) |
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
0.230	3.370
4.300	6.660
7.930	8.830
```

```sh
python3 -m firered_vad_ncnn.run sample/prepared.wav --threshold 0.6 --padding 0.2 --merge-silence 0.5 --json
```

```
{
  "wav": "sample/prepared.wav",
  "options": {"threshold": 0.6, "smooth_window": 5, "min_speech": 0.2, "min_silence": 0.2, "max_speech": 20.0, "merge_silence": 0.5, "padding": 0.2, "gain": true},
  "segments": [
    [0.04, 3.54],
    [4.12, 6.82],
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

`executable` defaults to `build/firered_vad` in this repository. `gain=False`
turns the gain off:

```python
segments = detect_speech("my.wav", gain=False)
```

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

NCNN must be a static library: configuration fails when it finds a shared one.

`scripts/setup.sh` runs `scripts/build_ncnn.sh` (NCNN `20261020`) only when
neither `NCNN_ROOT` nor `ncnn_DIR` is set and `runtime/ncnn/` is empty:

```sh
NCNN_ROOT=/path/to/ncnn/install sh scripts/setup.sh
```

The model uses the `Gemm` and `ConvolutionDepthWise1D` layers, so older NCNN
releases may fail to load it. NCNN `20260113` and `20261020` produce the same
result on the sample. To check another version, build against it and run the
[acceptance test](docs/testing.md#acceptance-test).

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
