# Tasks

## How to work

**TDD.** Port or write the tests first, then the code. A task is done when its acceptance passes.

**CHECK** is a comparison or measurement. If it fails, stop and report the numbers. Do not raise a target or a limit without the user's decision. **Target** and **limit** are defined in design decision 2: above the target, find and record the cause; above the limit, stop.

| Name | Meaning |
|---|---|
| `RUST <filter>` | `cargo test --locked <filter>`: exit 0 and at least one test ran |
| `PYALL` | `python3 -m unittest discover -s tests`: exit 0 |
| `SAMPLE` | `sample/prepared.wav` |
| `QUIET`, `LOUD` | `/opt/workspaces/fixtures/audio/S06.wav`, `/opt/workspaces/fixtures/audio/MTG_32006.wav` |
| `LONG` | `/opt/workspaces/fabian_cut.16.wav` |
| `OLD` | the C++ program, saved in task 1.1 as `$TMPDIR/baseline/nvad` |
| reference | design decision 6: C++ with `-ffp-contract=off` for samples and features, PyTorch for probabilities |

Temporary programs and their output go to `$TMPDIR`, not to the repository. Run independent slow checks in parallel.

## 1. Baseline

- [x] 1.1 Run the current C++ and Python tests, build the current program and save it as `OLD`. Accept: all tests pass, and `OLD` runs on `SAMPLE`.
- [x] 1.2 Save the reference values (design decision 6) as `tests/data/prepared_probabilities.f32` and `tests/data/prepared_probabilities_no_gain.f32`, mark `*.f32` as binary in `.gitattributes`, and add `tests/test_reference.py` with the limit 0.0001. The test prints the largest difference. Accept: the new test passes with the C++ program, and fails when one value in a temporary copy of a reference file is changed by 0.01.
- [x] 1.3 Write a temporary C++ program that dumps samples, features, features after gain and features after CMVN. Accept: dumps exist for `SAMPLE`, `QUIET` and `LOUD`, and the number of frames equals the number of lines printed by `OLD`.
- [x] 1.4 (User decision after task 4.4 exceeded its limit.) Use the references of design decision 6. Build the program of task 1.3 with `-ffp-contract=off`, dump `SAMPLE`, `QUIET`, `LOUD` and `LONG` with and without gain, and run PyTorch on the normalized features. Replace the two reference files in `tests/data/`. Accept: `tests/test_reference.py` passes with the Rust program. Measured: passes, largest difference 4.8e-7.

## 2. Rust project and model file

- [x] 2.1 Create `Cargo.toml`, `Cargo.lock`, `rust-toolchain.toml`, `.cargo/config.toml`, `src/lib.rs` and `src/main.rs` with the settings of design decision 4, and update `.gitignore`. Accept: `cargo build --release --locked` passes, and `git status` shows `.cargo/config.toml` but not `target/`.
- [x] 2.2 Replace `nvad/convert_to_ncnn.py` with `nvad/convert_model.py` (design decision 3), update `scripts/convert_model.sh`, and add the NNEF model and its checksum to `model/SOURCE.md`. Keep the NCNN files for now. Accept: two conversions give the same SHA-256, equal to the one in `model/SOURCE.md`; the CMVN files do not change.
- [x] 2.3 Write `build.rs` and the embedded data. Replace `ModelEmbedTest` with tests that run `cargo build` with a temporary `FIRERED_MODEL_DIR` and a shared target directory: wrong CMVN size, missing file, and rebuild after a changed file time. Accept: the tests pass; the error messages contain the file name, and the size when the size is wrong.

## 3. Audio code

- [x] 3.1 Port the WAV reader and the 24 tests of `test_wav.cpp` to `src/wav.rs`. Accept: `RUST wav` passes; samples of `SAMPLE`, `QUIET` and `LOUD` are equal to the C++ dumps.
- [x] 3.2 Port the FFT and the 8 tests of `test_fft.cpp` to `src/fft.rs`. Accept: `RUST fft` passes.
- [x] 3.3 Port the features and the 10 tests of `test_fbank.cpp` to `src/fbank.rs`. Accept: `RUST fbank` passes; the largest difference from the reference features on the three files is at most 1e-4 (target), limit 1e-3. Write the measured value in this task. Measured: 0 (bit-identical).
- [x] 3.4 Port the gain and the 7 tests of `test_feature_gain.cpp` to `src/gain.rs`. Accept: `RUST gain` passes; features after gain on the three files differ by at most 1e-4 (target), limit 1e-3. Write the measured value in this task. Measured: 0 (bit-identical).
- [x] 3.5 Port CMVN and the tests of `test_cmvn.cpp` to `src/cmvn.rs`. Tests of reading files at run time become tests of parsing embedded bytes. Accept: `RUST cmvn` passes; features after CMVN on the three files differ by at most 1e-4 (target), limit 1e-3. Write the measured value in this task. Measured: 0 (bit-identical).
- [x] 3.6 Update the unit test section of `docs/testing.md` for the Rust tests. Accept: every command in the section runs as written.

## 4. Model and command line

- [x] 4.1 Write `src/model.rs`: load the embedded model once and return one probability per frame. Accept: a unit test with 1, 19, 20, 21 and 100 frames returns the same number of finite values between 0 and 1.
- [x] 4.2 Write `src/cli.rs` and `src/main.rs` (design decision 5), with unit tests for the number format and the option parser, and a test in `tests/test_nvad_cli.py` for a closed output pipe. Accept: `RUST cli` passes; `tests/test_nvad_cli.py` passes with `NVAD_EXECUTABLE=target/release/nvad` and no skipped tests.
- [x] 4.3 CHECK Compare the messages. Run `OLD` and the Rust program with every invalid call in the tests, `--help`, no arguments, and a missing file. Accept: stdout, stderr and exit status are equal. Measured: 59 calls, 0 different.
- [x] 4.4 CHECK Compare the probabilities with the PyTorch reference on `SAMPLE`, `QUIET`, `LOUD` and `LONG`, with and without gain. Accept: equal frame counts, largest difference at most 1e-5 (target), limit 1e-4. Write the measured value in this task. Report the number of changed decisions at threshold 0.4. Also report the segments of `nvad.run` that differ from `OLD`; for `SAMPLE` they must be equal. Measured: 1.01e-6 (QUIET without gain; 7.2e-7 with gain), 0 changed decisions in 432,446 frames. Segments that differ from OLD, with gain: SAMPLE 0 of 30, LOUD 0 of 51, QUIET 4 of 177, LONG 6 of 543; each border moves by 0.01 s.

## 5. Switch the project to the Rust program

- [x] 5.1 Change `scripts/setup.sh` to the Cargo build with a copy to `build/nvad`. Replace the CMake and NCNN tests in `tests/test_self_contained.py` with the library checks of the requirement "One self-contained binary". Accept: `sh scripts/setup.sh` passes from a clean clone, including the acceptance and reference tests. User decision after this task: `scripts/setup.sh` only builds; the tests are separate commands.
- [x] 5.2 Rename `run_ncnn` to `run_program` in `nvad/run.py` and update its messages and the tests. Accept: `PYALL` passes, and `grep -rni ncnn nvad/run.py tests/` finds nothing.
- [x] 5.3 Change `.github/workflows/build.yml`: Rust instead of NCNN and CMake, Cargo cache, Rust and Python tests on all five platforms, and the license file from `cargo-about` (design decision 8). Accept: the workflow file has no NCNN or CMake steps, and `cargo about` runs locally without errors.
- [x] 5.4 Update `README.md` (setup, Windows build, custom model, conversion, size, and the time and memory values, measured with the new program on `LONG`; ask the user for the Intel value), `docs/testing.md`, `NOTICE` and `.github/release-notes.md`. Accept: every command for macOS runs as written; links to files in the repository work. Intel value measured by the user on Windows: 7.61 s, 654 MiB (C++ v1.0: 8.31 s, 1,721 MiB); nvad.exe 16.5 MB.
- [x] 5.5 CHECK All platforms. Ask the user for permission to push the branch, then run the workflow. Accept: all five jobs pass, with no skipped acceptance or reference test. Write the largest difference of each platform in this task. Measured on `SAMPLE` (with gain / without gain): linux-x86_64 2.98e-7 / 4.17e-7, linux-arm64 3.58e-7 / 4.17e-7, macos-arm64 4.77e-7 / 2.98e-7, macos-x86_64 3.58e-7 / 3.57e-7, windows-x86_64 3.58e-7 / 3.88e-7. Each platform: 63 Rust and 74 Python tests, none skipped (workflow run 51667048827).
- [x] 5.6 Set the permanent limit: 10 times the largest difference from tasks 4.4 and 5.5, rounded up to one digit, but not above 0.0001. Write it in `tests/test_reference.py`, the spec of this change, `design.md` and `proposal.md`. Accept: the reference test passes with the new limit, and all four files have the same value. Limit: 0.00002 (1.01e-6 × 10, rounded up).

## 6. Remove the C++ version

Start only after tasks 5.5 and 5.6 pass. The tag `v1.0` keeps the last C++ version.

- [x] 6.1 Remove from git: the C++ sources and tests, `CMakeLists.txt`, `cmake/`, the NCNN and sanitizer scripts, and the NCNN model files. Rewrite `model/README.md` and `model/SOURCE.md` for the NNEF file. Do not delete files that git ignores, such as `runtime/ncnn/`, `experiments/` and `build-sanitize/`; list them for the user. Accept: a search of tracked files for `ncnn` and `cmake`, without `openspec/changes/`, finds only the Purpose of the main spec and intended history notes, such as the link to the NCNN weights. The requirements of the main spec also name NCNN and CMake until this change is archived; the change replaces them.
- [x] 6.2 CHECK Final run from a clean clone: `sh scripts/setup.sh`, then `openspec validate migrate-to-tract --strict`. Accept: both pass. User decision after this task: `scripts/setup.sh` only builds; the tests are separate commands.

## Workflow follow-up

- When the change is archived, edit the Purpose of `openspec/specs/nvad-program/spec.md`: replace "one binary with NCNN" with "one binary with the inference engine". A change file cannot edit a Purpose.
