# Testing

The project has three groups of tests:

| Group | Language | What it checks | Needs |
|---|---|---|---|
| Rust unit tests | Rust | WAV reader, FFT, fbank features, gain, CMVN, model, command-line options | Rust |
| Python unit tests | Python | Command-line wrapper, post-processing, evaluation helpers | Python 3 |
| Integration tests | Python | The real `build/nvad` program with the real model, and the build | Built program, Rust; the sample for the acceptance and reference tests |

The Rust code of the project has no `unsafe` blocks (`#![forbid(unsafe_code)]`), so
the compiler checks memory access, and there is no separate sanitizer build.

## Quick start

Build everything and run all tests:

```sh
sh scripts/setup.sh
```

The script runs the Rust unit tests, builds `build/nvad`, and then runs all
Python tests.

To also run the acceptance and reference tests, download the sample first:

```sh
sh scripts/fetch_sample.sh
```

## Running tests separately

Rust unit tests:

```sh
cargo test --locked
```

Run only the Rust tests whose names contain a word, for example `wav`:

```sh
cargo test --locked wav
```

All Python tests (unit and integration):

```sh
python3 -m unittest discover -s tests -v
```

One Python test file:

```sh
python3 -m unittest discover -s tests -p test_nvad_cli.py -v
```

Set the `PYTHON` environment variable to use another interpreter in
`scripts/setup.sh`, for example `PYTHON=.venv/bin/python`.

## Rust unit tests

Location: at the end of each file in `src/`. `build.rs` embeds the model files
into the test program too.

| File | Main checks |
|---|---|
| `src/fft.rs` | Lookup tables; result equals a direct DFT (8 and 512 points); impulse and cosine inputs; inverse transform round trip |
| `src/fbank.rs` | Frame count; mel scale; silence and constant input give the log floor; a tone peaks in the expected mel bin; 2× amplitude adds log 4; a frame depends only on its own samples; repeated calls give the same result |
| `src/wav.rs` | PCM 8/16/32-bit and float 32-bit, including `WAVE_FORMAT_EXTENSIBLE`; all encodings of one signal give the same samples; stereo is averaged to mono; extra and odd-sized chunks are skipped; 18-byte `fmt` chunk; truncated, malformed and unsupported files are rejected |
| `src/gain.rs` | Signal level; valid and invalid settings; target gain; attack and release; first frame; the offset added to the features |
| `src/cmvn.rs` | Parsing float32 values; rejecting partial data; the model CMVN files have 80 values; normalization formula |
| `src/model.rs` | One probability between 0 and 1 per frame, for 1 to 100 frames |
| `src/cli.rs` | Options, defaults and error messages; number format; help text |

## Python unit tests

Location: `tests/`.

| File | Code under test |
|---|---|
| `test_run.py` | `nvad/run.py`: options, `detect_speech`, command-line errors. Uses a fake shell script instead of the real program. |
| `test_vad_postprocess.py` | `nvad/vad_postprocess.py` |
| `test_vad_eval.py` | `tests/vad_eval.py`, the metrics used by the acceptance test |
| `test_segment_planner.py` | `tests/segment_planner.py`, the planner used by the acceptance test |

## Integration tests

These tests run the real inference program. They are skipped when the program
is not built.

**`test_nvad_cli.py`** runs `build/nvad` with the model in `model/`
on small generated WAV files. It checks:

- one probability per 10 ms frame, each in [0, 1];
- silence gives probabilities below 0.5;
- the same input gives the same output;
- stereo with equal channels gives the same result as mono;
- the default CSV output: header, frame numbers, times, 0/1 speech column;
- the error and exit code 1 for a sample rate other than 16 kHz;
- `detect_speech` accepts the same encodings as the program (8-bit, float,
  `WAVE_FORMAT_EXTENSIBLE`, stereo);
- the error message and exit code 1 for each error: no arguments, missing WAV,
  audio shorter than one frame;
- a closed output pipe, for example with `| head`, is not an error.

**`test_self_contained.py`** checks that `build/nvad` uses only libraries of the
operating system. It also runs `cargo build` with changed copies of `model/`:
the build fails when a file is missing or a CMVN file has a wrong size, and
builds the program again when a file is newer.

**`test_reference.py`** and **`test_acceptance.py`** are described in the next sections.

`NVAD_EXECUTABLE` selects another build of the program for `test_nvad_cli.py`,
`test_reference.py` and `test_acceptance.py`, for example:

```sh
NVAD_EXECUTABLE=target/release/nvad python3 -m unittest discover -s tests
```

## Reference test

`tests/test_reference.py` runs the program on `sample/prepared.wav` with and
without gain, and compares each probability with the output of the original
PyTorch model in `tests/data/prepared_probabilities.f32` and
`prepared_probabilities_no_gain.f32`. The largest allowed difference is 0.0001;
the test prints the measured one. It is skipped when `sample/` is missing.

The input of the PyTorch model was made by the C++ version of the program (tag
`v1.0`), built with `-ffp-contract=off`: the compiler then does not join
multiplication and addition into one operation. The features of the Rust
program are bit-identical to that build on ARM.

## Acceptance test

`tests/test_acceptance.py` runs the whole pipeline (`detect_speech`) on
`sample/prepared.wav` and compares the segments with `sample/manifest.json`.
`scripts/fetch_sample.sh` downloads both files: a two-minute AMI recording
and its reference segmentation. The test is skipped when `sample/` is missing.

The manifest is a padded, merged segmentation envelope built from the AMI
human annotation, not raw frame-level VAD truth. The test therefore checks two
views:

- planned segments: raw segments passed through the manifest's planner
  (`tests/segment_planner.py`: 30 s maximum, 2 s merge gap, 0.5 s padding),
  for overlap with the manifest;
- raw segments, for endpoint agreement. They are compared with
  `tests/data/prepared_segments.json` (the raw segments of this program with
  the default gain, checked by listening), not with the manifest, because the
  manifest splits continuous speech at 1:14.57 and 1:41.71. If the gain
  defaults or the model change, make that file again and check it by listening.

The test passes when (`ACCEPTANCE_GATES` in `tests/test_acceptance.py`):

- precision >= 0.995, recall >= 0.98, and F1 >= 0.99;
- silence recall >= 0.85, which rejects an always-speech result;
- every manifest segment is covered by at least 0.95;
- no raw segment endpoint is farther than 0.1 seconds from its reference
  (`tests/data/prepared_segments.json`).

The current result (gain on): precision 0.9973, recall 0.9879, F1 0.9926,
silence recall 0.9144, raw endpoint error 0. The test prints these values on each run.

After an update of `tract`, run this test and the reference test.

## Terms

- **Unit test:** a test of one function or module on its own, often with
  generated input.
- **Integration test:** a test of several parts working together, here the
  real program with the real model.
- **Acceptance test:** an integration test on real data with pass/fail
  thresholds for quality.
- **CMVN:** normalization of features with stored means and inverse standard
  deviations (`model/cmvn_*.bin`).
