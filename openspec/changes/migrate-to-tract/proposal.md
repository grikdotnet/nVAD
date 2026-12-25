# Proposal

## Why

`nvad` needs two languages of build tooling and a separate NCNN build, and the model step takes most of the run time. tract, a Rust inference engine, runs the same FireRedVAD model without changes, faster and closer to the original PyTorch model. The specs and tests now describe the program in enough detail to port it safely.

Measurements on 2026-12-23 and 2026-12-24 (tract 0.23.12, Apple CPU, one thread, model step only):

| | NCNN, 32-bit | tract |
|---|---|---|
| Largest difference from PyTorch, synthetic input, 258,000 frames | 6.0e-7 | 1.4e-6 |
| Time, synthetic input, 258,000 frames | 6.9 s | 1.7 s |

The C++ program does not use NCNN this way: on ARM, NCNN uses 16-bit numbers by default. Measurements of the whole programs on the same computer:

| | C++ program `v1.0` | Rust program |
|---|---|---|
| Largest difference from PyTorch, `S06.wav`, 20 min | 4.5e-3 | 7.2e-7 |
| Frames with a changed speech decision at 0.4 from PyTorch, same recording | 8 of 120,454 | 0 |
| Time, `fabian_cut.16.wav`, 43.6 min | 6.7 s | 2.5 s |

## What Changes

- The program is rewritten in Rust: WAV reader, FFT, fbank features, adaptive gain, CMVN and command line. tract replaces NCNN. The program stays one file at `build/nvad` (`build\nvad.exe` on Windows).
- The command line, output format, messages, exit codes and gain algorithm do not change.
- **BREAKING (output values)**: probabilities follow the original PyTorch model. The limit is 0.00002 per frame, about 10 times the largest difference measured on the five platforms. On ARM, `v1.0` differs from PyTorch by up to 0.005, because NCNN uses 16-bit numbers there. Output therefore differs from `v1.0`: on ARM, probabilities change by up to 0.0063 in the measured recordings, and some segment borders move by 0.01 s.
- **BREAKING (build)**: Cargo replaces CMake, the C++ compiler setup and the NCNN build. The options `NCNN_ROOT`, `ncnn_DIR` and `-DFIRERED_MODEL_DIR` are removed. A custom model directory is given in the environment variable `FIRERED_MODEL_DIR`.
- **BREAKING (model files)**: `model/firered_vad_non_stream.nnef.tar` replaces the NCNN `.param` and `.bin` files. NNEF is a model format that tract reads. The CMVN files do not change.
- **BREAKING (Python API)**: `nvad.run.run_ncnn` becomes `run_program`. `detect_speech` and the command line of `nvad.run` do not change.
- The 55 C++ unit tests are ported to Rust. Tests that check CMake and NCNN are replaced by tests of the Cargo build.
- The executable grows from 6.8 MB to about 15 MB on macOS (measured: 14.6 MB for a test program with tract and the model).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `nvad-program`: the requirement for NCNN inside is replaced by a requirement that does not name the engine; the embedded model files and their build setting change; a new requirement limits the difference from the PyTorch model; the Python function is renamed.

`adaptive-feature-gain` does not change. Its requirements and tests apply to the new program as they are.

## Impact

- Code: `src/*.cpp`, `src/*.h`, `src/frontend/` and `tests/cpp/` are replaced by Rust code. `nvad/run.py` gets the new function name and messages. `nvad/convert_to_ncnn.py` becomes `nvad/convert_model.py`.
- Build: `CMakeLists.txt`, `cmake/`, `scripts/build_ncnn.sh`, `scripts/build_ncnn.ps1` and `scripts/test_sanitize.sh` are removed. `scripts/setup.sh` and `scripts/convert_model.sh` change.
- Dependencies: Rust 1.91 or newer and the crates in `Cargo.lock`. The first build downloads crates from crates.io. The conversion uses the Python package `tract` instead of `pnnx`.
- Releases: the GitHub workflow builds with Cargo on the same five platforms. Packages contain the licenses of tract and the other crates instead of the NCNN license.
- Documentation: `README.md`, `docs/testing.md`, `model/README.md`, `model/SOURCE.md`, `NOTICE`.
- Local experiment: `experiments/agc/firered_vad_agc.cpp` (not in git) includes headers from `src/frontend/` and NCNN. Its built program keeps working. To build it again, use a checkout of the tag `v1.0`.
- Out of scope: streaming, processing a file in parts to save memory, GPU support, new input formats, changes to the gain, the threshold or the post-processing, a Rust library API, and any update of the Hugging Face repository `grikdotnet/FireRedVAD-ncnn`.
