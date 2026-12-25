# Design

## Context

See `proposal.md` for the reasons and measurements. The program has about 770 lines of audio code (`src/frontend/`, `src/cmvn.h`, `src/feature_gain.h`) and a 300-line main program. The Python tests run `build/nvad` as a separate program, so most of them do not depend on its language.

Facts that shape the design:

- tract loads the existing ONNX export, `build/convert/firered_vad_non_stream.onnx`, without changes and with a variable number of frames.
- The Python package `tract` 0.23.12 can write the model as an NNEF tar file. Two exports of the same model contain the same files but have different checksums. After the tar entries are sorted and their times set to 0, the checksums are equal.
- `Fbank::Compute` carries a pre-emphasis state from one frame to the next. The state changes only the first sample of a frame, and the Povey window is 0 there, so it has no effect on the features. The test `fbank_repeated_compute_is_identical` checks this.
- On ARM, the C++ compiler may join a multiplication and an addition into one operation with one rounding. Rust does not do this by default. The features of the normal C++ build therefore differ from Rust by up to 4.1e-3. Built with `-ffp-contract=off`, C++ gives features that are bit-identical to Rust.
- On ARM, NCNN uses 16-bit numbers by default, and `v1.0` does not turn this off. Its probabilities differ from PyTorch by up to 4.5e-3. With 32-bit numbers the difference is about 1e-6. The output of `v1.0` is therefore not a good reference for the probabilities.

The project creates one build: NNEF only, optimized for speed, with thin link-time optimization (decisions 3 and 4). A test build with these settings and the model inside is 14.6 MB on macOS arm64. Its model step takes 1.7 s on `fabian_cut.16.wav` (43.6 min).

## Goals / Non-Goals

**Goals:**

- tract runs the model instead of NCNN, and the whole program is written in Rust.
- The command line, messages and output format stay the same, and each probability stays within 0.00002 of the PyTorch model.
- The program is still one self-contained file on all five release platforms.
- No `unsafe` code in the project's own Rust code.

**Non-Goals:**

- Better numeric methods. The port copies the current math.
- A public Rust library. The library part exists only for tests.
- Streaming or lower peak memory. The structure should not prevent them, but nothing is added for them.

## Decisions

### 1. Code layout

One Cargo package, `nvad`, in the repository root:

| File | Content | Replaces |
|---|---|---|
| `src/wav.rs` | WAV reader | `src/frontend/wav.h` |
| `src/fft.rs` | FFT | `src/frontend/fft.cc`, `fft.h` |
| `src/fbank.rs` | log-mel features | `src/frontend/fbank.h` |
| `src/gain.rs` | adaptive gain | `src/feature_gain.h` |
| `src/cmvn.rs` | normalization | `src/cmvn.h` |
| `src/model.rs` | embedded data and tract call | `src/model_data.h`, NCNN calls |
| `src/cli.rs` | options, help, output | `src/nvad.cpp` |
| `src/lib.rs`, `src/main.rs` | modules, entry point | `src/nvad.cpp` |
| `build.rs` | checks and embeds the model files | `cmake/embed_files.cmake` |

Unit tests are in the same file as the code they test. The C++ and Rust files have different names, so both programs can exist during the port.

No crates are used for WAV, FFT or features. The current code is small and has tests. A general crate could round differently, or accept or reject different WAV files. The only direct dependency is `tract`, with default features off. This excludes the ONNX loader and the GPU code.

### 2. Numeric port

- Keep the type (`f32` or `f64`) of every variable and the order of operations.
- Do not use `mul_add`.
- Do not port the pre-emphasis state. The first sample of each frame is 0 after the window.
- Compare each stage with its reference (decision 6) and record the largest difference:

| Values | Target | Limit |
|---|---|---|
| samples | equal | equal |
| features before gain, after gain and after CMVN, per value | 1e-4 | 1e-3 |
| probabilities, per frame | 1e-5 | 1e-4 |

If a target is exceeded, find the cause before the next stage starts. If the cause is only rounding, record it and continue. If a limit is exceeded, stop and report the numbers. Do not raise a target or a limit without the user's decision.

After all five platforms passed, the permanent limit for probabilities was set to 0.00002: 10 times the largest measured difference (1.01e-6), rounded up to one digit. A tighter limit finds small porting errors; the factor of 10 leaves room for rounding on other processors.

### 3. Model format: NNEF

The model file is `model/firered_vad_non_stream.nnef.tar`. `nvad/convert_model.py` exports ONNX as today, converts it with the Python package `tract`, and writes a tar with `graph.nnef` first, the other entries sorted by name, and all times 0. The checksum goes into `model/SOURCE.md`. The `tract` crate and Python package use the same exact version, 0.23.12.

Rejected alternative: embed the ONNX file. It needs no conversion step, but the program is larger and not faster.

### 4. Build

- `Cargo.lock` is in git, and scripts build with `--locked`.
- `rust-toolchain.toml` pins the Rust version. `Cargo.toml` states the minimum, 1.91.
- Release profile: `opt-level = 3`, `lto = "thin"`, `strip = true`, `panic = "abort"`.
- `scripts/setup.sh` only builds, and copies `target/release/nvad` to `build/nvad`. The tests are separate commands: `cargo test --locked` and `python3 -m unittest discover -s tests`. The workflow runs all three. The path `build/nvad` stays because `nvad.run` and users depend on it.
- `.cargo/config.toml` sets static linking of the C runtime for Windows. `.gitignore` ignores all names that start with a dot, so it needs an exception for `.cargo/`. It also needs `target/`.
- `build.rs` reads `FIRERED_MODEL_DIR` and tells Cargo to run again when this variable or one of the three files changes.

### 5. Command line details

- The help text, messages and order of checks are copied from `src/nvad.cpp`.
- C++ prints probabilities with `%.9g`. Rust has no such format, so `cli.rs` has a small function for it. Its unit test compares it with fixed strings made by C++, including 0, 1, values below 0.0001 and values that round up to a new digit.
- Numbers are parsed with Rust's `f64` parser, and only finite values are accepted. One difference: hexadecimal numbers such as `0x1E` were accepted by `strtod` and are now rejected as "not a finite number". No spec or test mentions them.
- File paths are handled as `OsString`, so paths that are not valid UTF-8 work.
- Output is written through a buffer. A closed output pipe, for example with `| head`, must not print a Rust panic message.

### 6. Reference values

Each stage has the most exact reference that exists:

| Stage | Reference |
|---|---|
| WAV reading, features, gain, normalization | C++ `v1.0`, built with `-ffp-contract=off` (multiplication and addition are not joined into one operation) |
| probabilities | the original PyTorch model (`nvad/fireredvad/`, 32-bit numbers), with the normalized features of this C++ build as input |

The probabilities of `sample/prepared.wav` with and without gain are stored in two float32 files in `tests/data/`. They stay in git and are the permanent test for "Results match the PyTorch model". A new Python test reads them with the standard library.

Rejected alternative: the output of the normal `v1.0` program. It contains the errors of 16-bit numbers on ARM, so the limit would have to be about 0.01, and small porting errors would not be found.

The spec does not require equality between processor types: tract chooses its fastest code for the processor at run time. The limit covers this. The test prints the largest difference, so the permanent limit can be chosen from the values of all platforms (decision 2).

### 7. Memory safety checks

`scripts/test_sanitize.sh` is removed. The crate has `#![forbid(unsafe_code)]`, and Rust checks array bounds. The script's tests for malformed WAV files are kept as Rust unit tests. Arithmetic on sizes from the WAV header uses checked operations, because release builds do not report integer overflow.

### 8. Licenses

`cargo-about` creates `LICENSES-third-party.txt` for each release package from `Cargo.lock`. A crate with a license that is not in the allowed list fails the job. `NOTICE` is updated.

## Risks / Trade-offs

- [tract was measured only on Apple ARM] → The GitHub workflow runs all tests on five platforms before the C++ code is removed. Speed on Intel is reported by the user or measured in the workflow.
- [The executable is about twice as large] → Accepted, because speed is more important than size.
- [Segments change compared with `v1.0` on ARM] → The changes come from the 16-bit numbers in `v1.0`. The acceptance test passes, and the segment comparison on four recordings shows only moves of 0.01 s.
- [Memory grows with the length of the recording] → Free the samples and features as soon as they are no longer needed. Measured for 43.6 minutes: 1.0 GB, against 1.7 GB for `v1.0`.
- [About 100 crates are compiled] → `Cargo.lock`, exact version for `tract`, license check. The first build took about 1.5 minutes on the test computer.

## Migration Plan

The tag `v1.0` already keeps the last C++ version.

1. Add the Rust program next to the C++ program. Port one stage at a time and compare it with its reference before the next one starts.
2. Switch `build/nvad`, the scripts and the workflow to Rust.
3. Only after all five release platforms pass, remove the C++ code and the NCNN files.

Rollback: before step 3, return the scripts to the C++ build. After step 3, use the tag `v1.0`.
