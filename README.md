# Voice Activity Detection with dynamic volume adjustment

This is a Voice Activity Detection utility. It achieves these goals:

1. A single executable that just works. The runtime, the model, and the pre-processing are included. No dependencies.
2. In real-life quiet recordings it detects speech significantly better.
3. It works with different WAV encodings.

### Dependence on the sound volume level

VAD models don't recognize quiet speech well. After a series of experiments, I implemented an adaptive gain of the sound volume.

Tests with 5 hours of recordings from AMI, NOTSOFAR, DiPCo, and AliMeeting public datasets:

| Group | Speech level | Missed without gain | Missed with gain |
|---|---|---|---|
| Quiet | −57 to −51 dBFS | 42% | 8% |
| Medium | −46 to −37 dBFS | 5.6% | 2.4% |
| Loud | −29 to −24 dBFS | about 1% | about 1% |

The share of frames that were wrongly marked as speech increased from 0.18% without gain to 1.94% with gain (% of total  duration, 200ms collar).

### Convenience

A voice activity detection model is only about 3 MB, but it usually needs a much larger runtime: over 600 MB for PyTorch or over 100 MB for ONNX Runtime. This solution is written in Rust. It embeds the [tract](https://github.com/sonos/tract) inference engine, the FireRedVAD model, and an application for adaptive volume adjustment. 

The program reads WAV files with a 16 kHz sample rate in these encodings:

* PCM 8-bit, 16-bit, or 32-bit;
* IEEE float 32-bit;
* WAVE_FORMAT_EXTENSIBLE with one of these encodings.

Files can have any number of channels. The program averages all channels to mono for the model.

The segmentation tool `nvad.run` accepts the same files.

A file with another sample rate is rejected with an error. 24-bit PCM and compressed formats (MP3, FLAC, OGG) are not supported.

### System resources

The executable file size is about 15 MB.

The sound recording is processed as a whole in one CPU thread. The memory consumption depends on the duration of the recording. 

Measurements of processing of a 43-minute recording:

* Time: 2.6 seconds (RTFx 1000) with Apple M5
* Peak memory footprint: 1.0 GB of RAM

## One-command setup

Prerequisites: macOS or Linux, [Rust](https://rustup.rs/) 1.91+, a C compiler
(Rust uses its linker), and Python 3.9+. With `rustup`, Cargo installs the Rust version
from `rust-toolchain.toml` automatically. The runtime tools use only the Python standard library.

```sh
sh scripts/setup.sh
```

`scripts/setup.sh` runs the Rust unit tests, builds the inference program `build/nvad`,
and runs the Python tests. The first build downloads the Rust packages listed in
`Cargo.lock` from crates.io.

Without the sample recording, the acceptance test is skipped. To download the sample, run:

```sh
sh scripts/fetch_sample.sh
```

## Building on Windows

Prerequisites: Visual Studio or Visual Studio Build Tools with the
"Desktop development with C++" workload, and [Rust](https://rustup.rs/) 1.91+.
Run these commands in PowerShell from the repository root:

```powershell
cargo build --release --locked
New-Item -ItemType Directory -Force build
Copy-Item target\release\nvad.exe build\
```

The program is `build\nvad.exe`. The inference engine, the model, and the C runtime
are linked statically, so the program does not need the Visual C++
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
0,0.000,0.00467061996,0
...
11770,117.700,0.55616653,1
11771,117.710,0.682798564,1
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

See [docs/testing.md](docs/testing.md): Rust unit tests, Python unit tests,
integration, reference and acceptance tests.

`scripts/fetch_sample.sh` downloads a two-minute AMI recording
from the
GitHub release `sample-v1` into `sample/` and checks SHA-256.

## Building with another model

The build embeds three files from `model/`: `firered_vad_non_stream.nnef.tar`,
`cmvn_means.bin` and `cmvn_istd.bin`. To embed files with the same names from another directory,
set the environment variable `FIRERED_MODEL_DIR` to its absolute path:

```sh
FIRERED_MODEL_DIR=/path/to/model sh scripts/setup.sh
```

## Model conversion

```sh
sh scripts/convert_model.sh
```

This command downloads the FireRedVAD checkpoint from Hugging Face, installs dependencies, and generates
the model in the NNEF format and the CMVN files in `model/`. It needs [uv](https://docs.astral.sh/uv/).

The last version with the NCNN engine is [`v1.0`](https://github.com/grikdotnet/nVAD/tree/v1.0). The FireRedVAD weights in the
NCNN format are in the [Hugging Face](https://huggingface.co/grikdotnet/FireRedVAD-ncnn) repository.

## Models and data

- `model/`: the converted fp32 model in the NNEF format
  (`firered_vad_non_stream.nnef.tar`) and CMVN statistics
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
