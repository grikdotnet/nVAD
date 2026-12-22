# Voice Activity Detection with dynamic volume adjustment

This is a Voice Activity Detection utility. It achieves these goals:

1. A single 6.5 MB executable that just works. The runtime, the model, and the pre-processing are included. No dependencies.
2. In real-life quiet recordings it detects speech significantly better.
3. It works with different WAV encodings.

## Why

Models for voice activity detection are about 3 MB, but the PyTorch runtime is over 600 MB, and ONNX Runtime is over 100 MB. This solution embeds the NCNN runtime, the FireRedVAD model, and an application for adaptive volume adjustment. The separate FireRedVAD weights in the NCNN format are in `model/`.

VAD models depend on the speech volume level. They don't recognize quiet speech well. After a series of experiments, I implemented an adaptive gain of the sound volume.

For 2.5 hours of quiet recordings of meetings from the public AMI dataset:

* the share of missed speech decreases from 37% (original) to 7% (with volume gain);
* the duration of the missed speech becomes 5 times shorter;
* the share of false positive frames increases from 0.6% to 2.2%.

The program reads WAV files with a 16 kHz sample rate in these encodings:

* PCM 8-bit, 16-bit, or 32-bit;
* IEEE float 32-bit;
* WAVE_FORMAT_EXTENSIBLE with one of these encodings.

Files can have any number of channels. The program averages all channels to mono for the model.

The segmentation tool `nvad.run` accepts the same files.

A file with another sample rate is rejected with an error. 24-bit PCM and compressed formats (MP3, FLAC, OGG) are not supported.

### System resource consumption

The sound recording is processed as a whole in one CPU thread.

Measurements for a 43-minute recording on an Apple M5:

* Time: 7 seconds, which is RTFx 377 (377 times faster than real time)
* Peak memory footprint: 1.7 GB of RAM
* 4.3 instructions per CPU cycle

## One-command setup

For Windows, see [Building on Windows](#building-on-windows).

Prerequisites: macOS or Linux, a C++ compiler, CMake 3.13+, Python 3.9+,
`curl`, and `unzip`. The runtime tools use only the Python standard library.

```sh
sh scripts/setup.sh
```

NCNN is downloaded and statically linked into the runtime engine.

`scripts/setup.sh` builds NCNN into `runtime/ncnn/` (once), builds the inference
program `build/nvad` and the C++ unit tests, and runs all tests.

Without the sample recording, the acceptance test is skipped. To download the sample, run:

```sh
sh scripts/fetch_sample.sh
```

## Building on Windows

Prerequisites: Visual Studio or Visual Studio Build Tools with the
"Desktop development with C++" workload, and CMake 3.15+ (a version that
supports your Visual Studio). Run the commands in PowerShell from the
repository root.

1. Download and build NCNN into `runtime/ncnn/` (once):

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\build_ncnn.ps1
   ```

2. Build the inference program and the C++ unit tests:

   ```powershell
   cmake -S . -B build
   cmake --build build --config Release
   ```

3. Run the C++ unit tests:

   ```powershell
   ctest --test-dir build -C Release --output-on-failure
   ```

The program is `build\nvad.exe`. NCNN, the model, and the C++ runtime
are linked statically, so the program does not need the Visual C++
Redistributable. The file is larger than on other systems, about 17 MB.

The commands in [Usage](#usage) work in PowerShell as written, for example
`build/nvad my.wav`. The segmentation tool needs Python 3.9+; if the `python3`
command is missing, use `python`:

```powershell
python -m nvad.run my.wav
```

To use your own NCNN, build it with `-DNCNN_BUILD_WITH_STATIC_CRT=ON`, or
configure nVAD with `-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreadedDLL` if NCNN
uses the DLL runtime (`/MD`). With the DLL runtime, `nvad.exe` needs the
Redistributable.

## Usage

### Inference program

```
build/nvad <wav_file> [options]
```

The file name is required, the other parameters are optional:

| Parameter | Default | Description |
|---|---|---|
| `wav_file` | required | Input audio file. |
| `--no-gain` | | Turns the gain off. |
| `--probabilities-only` | | Prints `<frame>\t<probability>` lines only. |
| `--threshold=P` | `0.4` | A frame with probability P or higher gets `speech` 1, number from 0 to 1. |
| `--target=DBFS` | `-23` | Target sound volume in dBFS, number <= 0. |
| `--silence-threshold=DBFS` | `-70` | Sound below this level (background noise) gets no gain; number, less than the target. |
| `--release-ms=MS` | `500` | Time (ms) to raise the gain when the sound gets quieter, number > 0. |
| `--attack-ms=MS` | `100` | Time (ms) to lower the gain when the sound gets louder, number > 0. |
| `--max-gain=DB` | `30` | Maximum volume gain in dB, number >= 0. |

The gain is on by default. It smoothly raises quiet input toward the target level and leaves loud parts as is.

Without the `--probabilities-only` flag, the program prints CSV: a header line, then one line per 10 ms frame:

```sh
build/nvad sample/prepared.wav
```

```
frame,time_s,probability,speech
0,0.000,0.00465393066,0
...
11770,117.700,0.557128906,1
11771,117.710,0.683105469,1
```

### Find speech segments

`python3 -m nvad.run` runs the inference program and adds post-processing:

* smooths the probabilities;
* skips false positives shorter than a short word;
* groups frames into speech segments;
* adds padding (extra sound at the beginning and the end of each segment).

It prints a list of speech intervals, one per line.

```sh
python3 -m nvad.run <wav_file> [options]
```

| Parameter | Default | Description |
|---|---|---|
| `wav_file` | required | Input WAV file |
| `--executable=PATH` | `build/nvad` | Inference program |
| `--frames` | | Print segments as frame numbers instead of seconds |
| `--json` | | Print JSON with the options and segments instead of text |
| `--no-gain` | | Turn off the gain that raises the level of quiet input (on by default) |
| `--threshold=P` | `0.4` | Probabilities at or above the threshold count as speech; float from 0 to 1 |
| `--padding=SEC` | `0` | Extend each segment by this at the start and the end, in seconds (float) |
| `--min-speech=SEC` | `0.2` | Minimum speech duration in seconds (float) |
| `--min-silence=SEC` | `0.2` | Minimum silence duration to end a segment, in seconds (float) |
| `--max-speech=SEC` | `20` | Split segments longer than this at the lowest probability, in seconds (float) |
| `--merge-silence=SEC` | `0` | Join segments separated by a pause shorter than this, in seconds (float) |
| `--smooth-window=FRAMES` | `5` | Probability smoothing window, in frames (int >= 1) |

Examples:

```sh
python3 -m nvad.run sample/prepared.wav
```

```sh
python3 -m nvad.run sample/prepared.wav --executable=build/nvad --threshold=0.5 --padding=0.2 --merge-silence=0.3 --json
```

### As a Python library

`detect_speech` takes the same options as keyword arguments, with underscores
instead of dashes, and returns a list of `(start, end)` pairs in seconds.
The package uses only the Python standard library.

```python
from nvad.run import detect_speech

segments = detect_speech("my.wav", padding=0.2, merge_silence=0.5)
```

`frames=True` returns `(start_frame, end_frame)` pairs instead of seconds.
`executable` defaults to `build/nvad` in this repository. `gain=False`
turns the gain off:

```python
segments = detect_speech("my.wav", gain=False)
```

## Testing

See [docs/testing.md](docs/testing.md): C++ unit tests, Python unit tests,
integration and acceptance tests, and the sanitizer build with leak check.

`scripts/fetch_sample.sh` downloads a two-minute AMI recording
(`prepared.wav`) and its reference segmentation (`manifest.json`) from the
GitHub release `sample-v1` into `sample/` and checks SHA-256. The sample is not stored
in git.

## Building with an existing NCNN

The root CMakeLists.txt can link an NCNN static library that you already have, so NCNN is not downloaded and compiled again. NCNN is embedded in the executable in both cases. It looks for NCNN library in this order:

1. An `ncnn` CMake target that already exists, for example when a parent
   project adds NCNN with `add_subdirectory` or `FetchContent`:

   ```cmake
   add_subdirectory(third_party/ncnn)
   add_subdirectory(third_party/nVAD)
   ```

2. An installed NCNN found with `find_package(ncnn CONFIG)`. Set `ncnn_DIR` to
   the directory with `ncnnConfig.cmake`, or `NCNN_ROOT` to the install prefix.
   The config file brings in NCNN's own dependencies, such as OpenMP or Vulkan.
3. The NCNN install in `runtime/ncnn/`, built by `scripts/build_ncnn.sh`
   (`scripts/build_ncnn.ps1` on Windows).
4. An install prefix under `NCNN_ROOT` with `include/` and `lib/libncnn.*` but
   no CMake config files.

NCNN must be a static library: configuration fails when it finds a shared one.

`scripts/setup.sh` runs `scripts/build_ncnn.sh` (NCNN `20261020`) only when
neither `NCNN_ROOT` nor `ncnn_DIR` is set and `runtime/ncnn/` is empty:

```sh
NCNN_ROOT=/path/to/ncnn/install sh scripts/setup.sh
```

## NCNN model conversion (to reproduce)

```sh
sh scripts/convert_model.sh
```

This command downloads the FireRedVAD checkpoint from Hugging Face, installs dependencies, and generates files in NCNN format in `model/`.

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
  Xiaohongshu (FireRedTeam); see `LICENSE`.
- AMI Meeting Corpus excerpt (GitHub release `sample-v1`, downloaded to `sample/`):
  CC BY 4.0, AMI Consortium.
