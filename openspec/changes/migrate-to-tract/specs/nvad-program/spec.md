# Spec Delta

## ADDED Requirements

### Requirement: One self-contained binary
The program SHALL be one executable file, `build/nvad` (`build\nvad.exe` on Windows), with the inference engine, the model and the CMVN statistics inside. At run time it SHALL depend only on libraries that are part of the operating system. On Windows it SHALL NOT need the Visual C++ Redistributable.

#### Scenario: Runtime libraries on macOS and Linux
- **WHEN** the dynamic libraries of `build/nvad` are listed (`otool -L` on macOS, `ldd` on Linux)
- **THEN** on macOS every entry is under `/usr/lib/` or `/System/Library/`
- **AND** on Linux every entry is `libc`, `libm`, `libgcc_s`, `libpthread`, `libdl`, the dynamic loader or `linux-vdso`

#### Scenario: Runtime libraries on Windows
- **WHEN** the DLL imports of `build\nvad.exe` are listed
- **THEN** no entry is `msvcp140.dll`, `vcruntime140.dll`, `vcruntime140_1.dll` or `api-ms-win-crt-*.dll`, and every entry is a DLL that comes with Windows

### Requirement: Results match the PyTorch model
For the same WAV and options, the speech probability of each frame SHALL differ by at most 0.00002 from the reference values in `tests/data/`. The reference values are the output of the original PyTorch model for `sample/prepared.wav`, with the default gain and with `--no-gain`. The input of the PyTorch model SHALL be the normalized features of C++ `v1.0`, built without joining multiplication and addition into one operation. The number of frames SHALL be equal.

#### Scenario: Default gain
- **WHEN** the program runs on `sample/prepared.wav` with `--probabilities-only`
- **THEN** it prints one line per reference value, and every probability is within 0.00002 of its reference value

## MODIFIED Requirements

### Requirement: Model embedded at build time
The build SHALL embed three files into `nvad`: the model `firered_vad_non_stream.nnef.tar`, `cmvn_means.bin` and `cmvn_istd.bin`. They SHALL be read from the directory in the environment variable `FIRERED_MODEL_DIR`, default `model/`. A change to any of the three files SHALL cause `nvad` to be rebuilt by the next build. The build SHALL fail when a file is missing or when a CMVN file is not 80 little-endian float32 values (320 bytes).

#### Scenario: Gain off reproduces the old output
- **WHEN** the program runs on `sample/prepared.wav` with `--probabilities-only --no-gain`
- **THEN** it prints one line per reference value for `--no-gain`, and every probability is within 0.00002 of its reference value

#### Scenario: Model change triggers a rebuild
- **WHEN** one of the three model files gets a newer modification time and the build runs again
- **THEN** the build embeds the files again and relinks `nvad`

#### Scenario: Wrong CMVN size
- **WHEN** `FIRERED_MODEL_DIR` points to a directory whose `cmvn_means.bin` is not 320 bytes
- **THEN** the build fails with a message naming the file and its size

#### Scenario: Missing model file
- **WHEN** `FIRERED_MODEL_DIR` points to a directory without one of the three files
- **THEN** the build fails with a message naming the missing file

### Requirement: Python tool
`nvad.run` SHALL call the program with the WAV path and options only. The function that runs the program SHALL be named `run_program`; the name `run_ncnn` SHALL be removed. The tool SHALL NOT have a `--model-dir` option or a `model_dir` parameter. The tool SHALL use the gain by default. `--no-gain` on the command line, or `gain=False` in `detect_speech`, SHALL pass `--no-gain` to the program. The JSON output SHALL record whether the gain was on.

#### Scenario: Default command line
- **WHEN** `detect_speech` runs with default options
- **THEN** the program is called with exactly `<wav_file> --probabilities-only`

#### Scenario: Gain turned off
- **WHEN** `detect_speech` runs with `gain=False`
- **THEN** the program command line contains `--no-gain`

#### Scenario: JSON output records the switch
- **WHEN** the tool runs with `--no-gain --json`
- **THEN** the JSON `options` object contains `"gain": false`

#### Scenario: Model directory option is rejected
- **WHEN** the tool runs with `--model-dir model`
- **THEN** argparse rejects the option and the tool exits with status 2

## REMOVED Requirements

### Requirement: One binary with NCNN inside
**Reason**: tract replaces NCNN, and CMake is no longer used. The new requirement "One self-contained binary" keeps the promise to the user without naming the engine.
**Migration**: Build with `scripts/setup.sh` or Cargo. `NCNN_ROOT` and `ncnn_DIR` have no replacement, because the engine is a crate pinned in `Cargo.lock`.
