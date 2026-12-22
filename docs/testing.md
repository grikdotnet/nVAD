# Testing

The project has three groups of tests:

| Group | Language | What it checks | Needs |
|---|---|---|---|
| C++ unit tests | C++ | WAV reader, FFT, fbank features, CMVN | CMake, a C++ compiler |
| Python unit tests | Python | Command-line wrapper, post-processing, evaluation helpers | Python 3 |
| Integration tests | Python | The real `build/nvad` program with the real model | Built program; the sample for the acceptance test |

A sanitizer build runs the C++ unit tests and the integration tests again with
memory and undefined-behaviour checks, and checks for memory leaks.

## Quick start

Build everything and run all tests:

```sh
sh scripts/setup.sh
```

The script builds NCNN (once), builds `build/nvad` and
`build/nvad_unit_tests`, runs the C++ unit tests with `ctest`, and then
runs all Python tests.

To also run the acceptance test, download the sample first:

```sh
sh scripts/fetch_sample.sh
```

## Running tests separately

C++ unit tests:

```sh
cmake --build build
ctest --test-dir build --output-on-failure
```

C++ unit tests on Windows, in PowerShell. First build NCNN as described in
[Building on Windows](../README.md#building-on-windows), then run:

```powershell
cmake -S . -B build
cmake --build build --config Release
ctest --test-dir build -C Release --output-on-failure
```

Run only the C++ tests whose names contain a word, for example `wav`:

```sh
build/nvad_unit_tests wav
```

All Python tests (unit and integration):

```sh
python3 -m unittest discover -s tests -v
```

One Python test file:

```sh
python3 -m unittest discover -s tests -p test_nvad_cli.py -v
```

Sanitizer build and leak check:

```sh
sh scripts/test_sanitize.sh
```

Set the `PYTHON` environment variable to use another interpreter, for example
`PYTHON=.venv/bin/python`.

## C++ unit tests

Location: `tests/cpp/`. They build into one program,
`nvad_unit_tests`. They do not need NCNN or the model, except one test
that reads the CMVN files in `model/`.

| File | Code under test | Main checks |
|---|---|---|
| `test_fft.cpp` | `src/frontend/fft.cc` | Lookup tables; result equals a direct DFT (8 and 512 points); impulse and cosine inputs; inverse transform round trip |
| `test_fbank.cpp` | `src/frontend/fbank.h` | Frame count; mel scale; silence and constant input give the log floor; a tone peaks in the expected mel bin; 2× amplitude adds log 4; a frame depends only on its own samples; repeated calls give the same result |
| `test_wav.cpp` | `src/frontend/wav.h` | PCM 8/16/32-bit and float 32-bit, including `WAVE_FORMAT_EXTENSIBLE`; all encodings of one signal give the same samples; stereo is averaged to mono; extra and odd-sized chunks are skipped; 18-byte `fmt` chunk; truncated, malformed and unsupported files are rejected |
| `test_cmvn.cpp` | `src/cmvn.h` | Reading float32 files; rejecting missing and partial files; the model CMVN files have 80 values; normalization formula |

The tests use a small built-in harness, `tests/cpp/test_harness.h`, instead of
an external framework, so the build downloads nothing:

- `TEST(name) { ... }` defines a test.
- `CHECK(cond)`, `CHECK_EQ(a, b)` and `CHECK_NEAR(a, b, tol)` report a failure
  and let the test continue.
- `testing::temp_dir()` returns the directory for temporary files (`$TMPDIR`,
  or `/tmp`).

To add a test file, create `tests/cpp/test_<name>.cpp` and add it to the
`nvad_unit_tests` source list in `CMakeLists.txt`.

The CMake option `FIRERED_BUILD_TESTS` (default `ON`) controls whether the unit
tests are built.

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
  audio shorter than one frame, missing CMVN files, missing model files.

**`test_acceptance.py`** is described in the next section.

`NVAD_EXECUTABLE` selects another build of the program for both files,
for example:

```sh
NVAD_EXECUTABLE=build-sanitize/nvad python3 -m unittest discover -s tests
```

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

To check another NCNN version, build against it and run this test.

## Sanitizer build and leak check

`scripts/test_sanitize.sh` does the following:

1. Builds `nvad` and the unit tests into `build-sanitize/` with
   AddressSanitizer and UndefinedBehaviorSanitizer (CMake option
   `FIRERED_SANITIZE=ON`).
2. Runs the C++ unit tests.
3. Runs `test_nvad_cli.py` and `test_acceptance.py` against
   `build-sanitize/nvad`.
4. Checks for memory leaks:
   - **Linux:** LeakSanitizer runs as part of AddressSanitizer in steps 2 and 3.
   - **macOS:** LeakSanitizer is not available. The script builds an
     uninstrumented debug copy into `build-sanitize/plain/`, signs it with the
     `get-task-allow` entitlement, and runs the unit tests and the program
     under the system `leaks --atExit` tool. Reports are saved as
     `build-sanitize/plain/leaks_*.txt`.

Any sanitizer report makes the program exit with code 23, so the tests fail.
Normal errors use exit code 1, so they cannot hide a sanitizer report.

NCNN itself is not built with sanitizers. Errors inside NCNN are found only when
our code touches the bad memory; NCNN leaks are found by the leak check.

The debug binaries in `build-sanitize/plain/` are signed so that tools can read
their memory. Do not ship them.

## Terms

- **Unit test:** a test of one function or module on its own, often with
  generated input.
- **Integration test:** a test of several parts working together, here the
  real program with the real model.
- **Acceptance test:** an integration test on real data with pass/fail
  thresholds for quality.
- **AddressSanitizer (ASan):** compiler checks that stop the program on
  out-of-bounds memory access, use after free, and similar errors.
- **UndefinedBehaviorSanitizer (UBSan):** compiler checks for undefined
  behaviour such as signed integer overflow.
- **LeakSanitizer (LSan):** the memory-leak checker inside ASan.
- **CMVN:** normalization of features with stored means and inverse standard
  deviations (`model/cmvn_*.bin`).
- **Entitlement:** a permission written into a macOS binary's signature.
  `get-task-allow` lets tools such as `leaks` read the process memory.
