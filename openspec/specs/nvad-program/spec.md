# nvad-program Specification

## Purpose

Defines `build/nvad` as a program: one binary with NCNN, the model and the CMVN statistics inside; its command line (WAV path, options, short help, error messages); and how the Python tool `nvad.run` calls it. The gain algorithm that the options control is in the `adaptive-feature-gain` spec.

## Requirements

### Requirement: One binary with NCNN inside
The build SHALL link NCNN into `nvad` statically. CMake configuration SHALL fail with a message naming NCNN when the NCNN library it finds is a shared library. The program SHALL depend at run time only on the C and C++ runtime libraries of the operating system.

#### Scenario: Runtime libraries
- **WHEN** the dynamic libraries of `build/nvad` are listed (`otool -L` on macOS, `ldd` on Linux)
- **THEN** no entry contains `ncnn`, and every entry is a system C/C++ runtime library (`libSystem`, `libc++`, `libc`, `libstdc++`, `libm`, `libgcc_s`, `libpthread`, the dynamic loader, `linux-vdso`)

#### Scenario: Shared NCNN is rejected
- **WHEN** CMake is configured with an NCNN whose library is a shared library
- **THEN** configuration fails and the message names NCNN and static linking

### Requirement: Model embedded at build time
The build SHALL embed four files into `nvad`: the NCNN param file, the NCNN weights file, `cmvn_means.bin` and `cmvn_istd.bin`. They SHALL be read from the directory in the CMake variable `FIRERED_MODEL_DIR`, default `model/`. A change to any of the four files SHALL cause `nvad` to be rebuilt by the next build. The build SHALL fail when a file is missing or when a CMVN file is not 80 little-endian float32 values (320 bytes).

#### Scenario: Gain off reproduces the old output
- **WHEN** the program runs with `--no-gain` on a WAV file
- **THEN** its output is byte-identical to the output of the program before this change run with the files from `model/`

#### Scenario: Model change triggers a rebuild
- **WHEN** one of the four model files gets a newer modification time and the build runs again
- **THEN** the build regenerates the embedded data and relinks `nvad`

#### Scenario: Wrong CMVN size
- **WHEN** `FIRERED_MODEL_DIR` points to a directory whose `cmvn_means.bin` is not 320 bytes
- **THEN** the build fails with a message naming the file and its size

### Requirement: The program reads only the WAV
The program SHALL NOT open any file except the WAV given on its command line.

#### Scenario: Run from an empty directory
- **WHEN** the binary is copied alone into an empty temporary directory and run there with an absolute WAV path
- **THEN** it exits with status 0 and prints the same output as `build/nvad` on the same WAV

### Requirement: Command line
The program SHALL take exactly one positional argument, the WAV path, followed by options: `nvad <wav_file> [options]`. After the WAV path, the program SHALL accept, in any order: the switches `--probabilities-only` and `--no-gain`, and the settings `--threshold`, `--target`, `--silence-threshold`, `--attack-ms`, `--release-ms`, `--max-gain`. A setting SHALL take its value in the same argument (`--max-gain=30`) or in the next argument (`--max-gain 30`). Any setting not given keeps its default.

#### Scenario: WAV path only
- **WHEN** the program runs with only the path of a valid WAV file
- **THEN** it exits with status 0 and prints the CSV output of the "Output format" requirement

#### Scenario: Options in any order
- **WHEN** `--release-ms=2000` is given before `--probabilities-only`
- **THEN** the program prints `<frame>\t<probability>` lines computed with release 2000 ms

#### Scenario: Both value forms are equal
- **WHEN** the program runs once with `--max-gain=20` and once with `--max-gain 20`
- **THEN** the two outputs are byte-identical

#### Scenario: Settings with the gain off
- **WHEN** `--no-gain` is given together with any gain setting
- **THEN** the program prints an error naming the argument and the help, and exits with status 1

### Requirement: Output format
By default the program SHALL print CSV to stdout: the header line `frame,time_s,probability,speech`, then one line per 10 ms frame. `frame` is the frame index from 0; `time_s` is the frame start in seconds with three decimals (`117.680`, no unit suffix); `probability` is the model output with 9 significant digits; `speech` is `1` or `0`. With `--probabilities-only` the program SHALL print only `<frame>\t<probability>` lines, with no header.

#### Scenario: CSV output
- **WHEN** the program runs on `sample/prepared.wav` with no options
- **THEN** the first lines are `frame,time_s,probability,speech`, `0,0.000,<probability>,<0 or 1>`, `1,0.010,...`

### Requirement: Speech threshold
In the default CSV output, the program SHALL set `speech` to `1` when the probability is at or above `--threshold`, and `0` otherwise. The default SHALL be 0.4, the same as the `threshold` default of `nvad.run`. `--threshold` is not a gain setting: it SHALL be accepted together with `--no-gain`. It SHALL NOT change the `--probabilities-only` output.

#### Scenario: Default threshold
- **WHEN** the program runs without `--threshold`
- **THEN** frames with probability at or above 0.4 have `speech` 1, and the others 0

#### Scenario: Threshold with the gain off
- **WHEN** the program runs with `--threshold=0.7 --no-gain`
- **THEN** it exits with status 0 and frames with probability at or above 0.7 have `speech` 1

### Requirement: Short help
The program SHALL print a short help to stdout when it runs with no arguments, with options but no WAV path, or with `-h` / `--help` as the only argument. The help SHALL contain: a `Usage:` line; the positional argument `wav_file`; the eight options of the "Command line" requirement, one per line, each with its unit and its default (for the gain settings, from the `adaptive-feature-gain` spec); one example call. It SHALL be at most 25 lines.

#### Scenario: No WAV path
- **WHEN** the program runs with no arguments, or with `--no-gain` as the only argument
- **THEN** it prints the help to stdout and exits with status 1

#### Scenario: Help requested
- **WHEN** the program runs with `--help` (or `-h`) as the only argument
- **THEN** it prints the same help to stdout and exits with status 0

#### Scenario: Example call works
- **WHEN** the example call from the help is run from the repository root with `sample/prepared.wav` present
- **THEN** it exits with status 0 and prints one line per frame

### Requirement: Invalid options are rejected
The program SHALL print one error line naming the bad argument to stderr, print the short help to stdout, and exit with status 1, before reading the WAV, when an option is unknown, repeated, missing its value, not a finite number, or outside its valid range. Valid ranges: 0 ≤ `threshold` ≤ 1; `target` ≤ 0 dBFS; `silence_threshold` < `target`; `attack_ms` > 0; `release_ms` > 0; `max_gain` ≥ 0 dB.

#### Scenario: Unknown option
- **WHEN** the argument after the WAV path is `--probabilities`
- **THEN** the program prints `error: --probabilities: unknown option` to stderr and the help to stdout, and exits with status 1

#### Scenario: Extra positional argument
- **WHEN** an argument after the WAV path is not an option, for example `extra.wav`
- **THEN** the program prints `error: extra.wav: unknown option` to stderr and the help to stdout, and exits with status 1

#### Scenario: Invalid values and repeats
- **WHEN** any of these is given: `--max-gain=-1`; `--silence-threshold=-20` with the default `target`; `--attack-ms=100` twice; `--max-gain` with no value; `--max-gain=nan`; `--threshold=1.5`
- **THEN** for each, the program prints one error line naming the argument to stderr and the help to stdout, and exits with status 1

### Requirement: Missing WAV file is reported
When the WAV file does not exist, the program SHALL print exactly one line to stderr, `error: <wav_file>: file not found`, print nothing to stdout, and exit with status 1. Other WAV read errors keep their current messages.

#### Scenario: WAV file does not exist
- **WHEN** the program runs with the path of a file that does not exist
- **THEN** stderr is exactly `error: <path>: file not found` followed by a newline, stdout is empty, and the exit status is 1

### Requirement: Python tool
`nvad.run` SHALL call the program with the WAV path and options only. The `--model-dir` command line option, the `model_dir` parameter of `detect_speech` and `run_ncnn`, and `DEFAULT_MODEL_DIR` SHALL be removed. The tool SHALL use the gain by default. `--no-gain` on the command line, or `gain=False` in `detect_speech`, SHALL pass `--no-gain` to the program. The JSON output SHALL record whether the gain was on.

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
