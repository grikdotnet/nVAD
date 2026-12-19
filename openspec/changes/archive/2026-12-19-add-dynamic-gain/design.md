# Design

## Context

`src/firered_vad.cpp` takes five positional arguments (model param, model weights, CMVN means, CMVN istd, WAV) and runs: WAV reading → `vad::Fbank(80, 16000, 400, 160)` → `vad::apply_cmvn` (`src/cmvn.h`) → NCNN → one probability per 10 ms frame. Today the program reads `--probabilities-only` only as the exact 6th argument and ignores anything else.

NCNN is already linked statically: `runtime/ncnn/lib/libncnn.a`, and `otool -L build/firered_vad` lists only `libSystem` and `libc++`. But `CMakeLists.txt` accepts any NCNN it finds, including a shared one. The model files are tracked in git under `model/` (param 10 KB, weights 2.35 MB, CMVN 2 × 320 B) and are read at run time. The bundled NCNN has `NCNN_STRING 1`, so `Net::load_param_mem` (text param from memory) is available; `Net::load_model(const unsigned char*)` reads the weights from memory without a copy if the pointer is 4-byte aligned.

The experiment program `experiments/agc/firered_vad_agc.cpp` already implements the gain (functions `frame_rms`, `agc_log_gains`, the offset loop before CMVN). It was checked twice:

- with no gain, its output is byte-identical to `build/firered_vad`;
- −6 dB applied to the features vs −6 dB applied to the audio: largest probability difference 0.049, mean 0.00046 (int16 rounding).

The experiment program has research-only parts (fixed dB gain, centered windows, gain dump, `min_gain` switch) and no option validation. This change does not copy those parts.

The frontend has dither 0, and its DC removal and pre-emphasis are linear. So adding `2·ln(g)` to every log-mel bin of a frame is the same as multiplying that frame's samples by `g`. The only differences are bins at the `1e-20` log floor and the one pre-emphasis sample carried over from the previous frame.

Requirements are in `specs/adaptive-feature-gain/spec.md` and `specs/firered-vad-program/spec.md`; motivation and numbers are in `proposal.md`.

## Goals / Non-Goals

**Goals:**

- Move the tested algorithm (boost only, 100/500) into the main program with no change in its math, so the experiment results stay valid.
- Keep the gain code testable without NCNN and without a model.
- One binary that runs alone: NCNN, the model and the CMVN statistics inside; only the WAV is read.
- No new build tools or dependencies.

**Non-Goals:**

- Centered (look-ahead) smoothing of the gain or the probabilities. The experiment showed it is no better (`report.md`, section 5.5).
- Attenuation of loud input. The experiment showed no metric changes by more than 1 %.
- A streaming (frame-by-frame) API. The program is offline; the warm-up initial gain reads ahead up to `release_ms`.
- Retuning the post-processing threshold.
- Loading a model from files at run time. A custom model needs a rebuild with `FIRERED_MODEL_DIR`.
- Changing anything under `experiments/`. The experiment program `experiments/agc/firered_vad_agc.cpp` keeps its model arguments. The checks only run the experiment program and `experiments/agc/evaluate.py`; extra variants go into a driver script in `$TMPDIR`.

## Decisions

### 1. Header-only unit `src/feature_gain.h`

Contents, in namespace `vad`:

- `struct FeatureGainSettings` with the five settings in the units of the command line and their defaults: `target_db` −23 (dBFS), `silence_threshold_db` −70 (dBFS), `attack_ms` 100, `release_ms` 500, `max_gain_db` 30;
- `bool ValidateFeatureGainSettings(const FeatureGainSettings&)`;
- `std::vector<double> FrameRms(samples, num_frames, frame_len, frame_shift)`;
- `std::vector<double> FrameLogGains(rms, settings, frame_shift_ms)`, which returns `ln(gain)` per frame;
- `void ApplyFeatureGain(samples, frame_len, frame_shift, settings, features, num_frames, feat_dim)`, which calls the two functions above and adds `2·L` to every bin.

Why header-only: it follows `src/cmvn.h` and `src/frontend/fbank.h`, so `CMakeLists.txt` needs no new source in `firered_vad`. The unit tests include the header directly.

Alternative: a `.cc` file added to both targets. It is rejected because it adds build changes with no benefit at this size.

### 2. Port the experiment math as is

`FrameLogGains` is `agc_log_gains` with `min_gain` fixed at 1, after converting the dB settings once: target level = `10^(target_db/20)`, silence level = `10^(silence_threshold_db/20)`, `log_max = max_gain_db · ln(10) / 20`. Settings stay in dB in the struct so that the usage text, the defaults and the tests use the same numbers as the user.

- clamps in the log domain;
- `α` chosen by comparing the target with the current `L`;
- silent frames return 0 and do not touch `L`;
- warm-up window = `ceil(release_ms / 10)` frames from the first non-silent frame.

The computation is done in `double`, and the offset is added as `float`.

The code skips the add when the offset is exactly 0. This keeps `--no-gain`, loud input and silent input bit-exact with the old program.

Alternative: recompute the gain on samples and rerun fbank. It is rejected: two fbank passes and different rounding, for no gain in accuracy.

### 3. Option parsing in `firered_vad.cpp`

`argv[1]` is the WAV path unless it starts with `-`. A small loop over `argv[2..]` handles the options, with a table of the five settings (`--target`, `--silence-threshold`, `--attack-ms`, `--release-ms`, `--max-gain`), plus the switches `--probabilities-only` and `--no-gain`.

- Option names have no `agc-` prefix: the program has no other numeric settings, so the short names are not ambiguous.
- A setting takes its value after `=` in the same argument, or from the next argument. Both forms go through the same number parser.
- Numbers are parsed with `strtod`, and the whole string must be consumed.
- A `seen` flag per option detects repeats.
- Validation runs before the WAV is read and before the model is loaded.
- The short help is one constant string, printed to stdout (as today). Layout:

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

  The program name in the help is `argv[0]`.
- No arguments, or options with no WAV path: help, exit 1 (kept from today; `test_usage_without_arguments` expects 1). `-h` / `--help`: help, exit 0.
- A WAV path that does not exist: after option validation and before `WavReader::Open`, the program opens the file with `fopen`; when it fails with `errno == ENOENT`, it prints `error: <wav_file>: file not found` and exits 1. This replaces the two lines printed today (`Error opening …` from `WavReader` and `Failed to read wav: …`) for this case. `WavReader` itself is not changed.
- An invalid option: one line on stderr, `error: <argument>: <reason>`, then the help on stdout, exit 1. Any argument after the WAV path that is not in the option table, including one that does not start with `--`, gets the reason `unknown option`.

`--no-gain` together with any gain setting is an error. A tuning value that is silently ignored would hide a mistake.

Alternative: `getopt_long`. It is rejected because it is not available with MSVC, and `CMakeLists.txt` keeps Windows in mind.

### 4. Python tool

`run_ncnn(executable, wav_path, gain=True)` calls `<executable> <wav_path> --probabilities-only` and appends `--no-gain` when `gain` is false. `model_dir`, `DEFAULT_MODEL_DIR` and `--model-dir` are removed (no deprecation period: the program can no longer use them).

`detect_speech(wav_path, executable=DEFAULT_EXECUTABLE, gain=True, **options)` takes `gain` as a separate keyword, not as part of `DEFAULT_OPTIONS`. This is because `DEFAULT_OPTIONS` maps one-to-one to post-processing settings that `postprocess_config` validates.

The command line gets `--gain/--no-gain` (`argparse.BooleanOptionalAction`, Python ≥ 3.9). The JSON `options` object gets `"gain": true|false`.

The five tuning options are not exposed in Python: tuning is a research task, and the experiment harness calls its own program. They can be added later without changing the spec of the program.

### 5. Tests (TDD)

Every behavior is built test-first. One task in `tasks.md` covers one behavior: write its tests, then the code.

- A task is accepted when its tests pass on the new code and the whole suite passes. The failure of a new test before the code exists is not checked: the tests verify the code, not themselves.
- Refactoring happens only with all tests passing.
- Each property is tested once, at the lowest level that can test it: the math in C++ unit tests; parsing and wiring in program tests; the tool's command line in Python tool tests. Program tests do not repeat C++ cases.
- Lists of similar cases are table-driven tests with `subTest`. Test signals come from shared helpers (listed in `tasks.md`).
- One-time comparisons with the old program use one command, `CMP_BASELINE` (defined in `tasks.md`).
- Checks of existing code and one-time comparisons are marked `CHECK`. If one fails, work stops and the numbers are reported.

Test locations:

- C++ unit tests in `tests/cpp/test_feature_gain.cpp`, using the existing `test_harness.h`. They run on synthetic sample vectors: sine waves at set dBFS levels, steps, zeros, DC offset. No NCNN or model is needed.
- Program tests in `tests/test_firered_vad_cli.py`: option parsing, defaults vs explicit values, `--no-gain`, scale invariance.
- Build tests in `tests/test_self_contained.py`: static NCNN, rejected shared NCNN, CMVN size check. They run `cmake` in temporary directories and are skipped when `cmake` is missing.
- README test in `tests/test_readme.py`: runs every program and tool command in README code blocks and checks that the help in README equals `firered_vad --help`.
- Python tool tests in `tests/test_run.py`: a fake executable records its argv. Check what the existing tests already use and follow it.

### 6. Byte-identity check against the old program

The test "`--no-gain` equals the program before this change" needs the old binary. It is a one-time check during implementation, not a permanent test:

- build HEAD into `$TMPDIR`;
- run it on `sample/prepared.wav` and on one quiet and one loud fixture;
- `cmp` the outputs.

The permanent tests cover the same property indirectly: loud input and silent input give the same output with and without the gain, and the `--no-gain` path skips all gain code.

### 7. Embed the model with a CMake script

A new script `cmake/embed_files.cmake` runs in CMake script mode (`cmake -P`) from `add_custom_command`. The command lists the four model files in `DEPENDS`, so a changed file regenerates the output and relinks the program. The script:

- reads each file with `file(READ ... HEX)`;
- checks that each file exists and that each CMVN file is 320 bytes (80 float32), and fails with the file name and size otherwise;
- writes `${CMAKE_BINARY_DIR}/generated/model_data.cc` with, in namespace `vad::model_data`:
  - `alignas(4) const unsigned char kWeights[]` and its size;
  - `const char kParam[]`, NUL-terminated, for `Net::load_param_mem`;
  - `alignas(4) const unsigned char kCmvnMeans[]`, `kCmvnIstd[]` and their sizes;
- a small header `src/model_data.h` declares them.

The program then:

- loads the param with `net.load_param_mem(kParam)` and the weights with `net.load_model(kWeights)`; it checks that `load_model` consumed exactly the weights size;
- copies the CMVN arrays into `std::vector<float>` with `memcpy` (the files are little-endian; the program already assumes a little-endian host when it reads the `.bin` files);
- no longer calls `load_binary_vector` or `fopen` for the model.

`FIRERED_MODEL_DIR` (CMake cache path, default `${CMAKE_CURRENT_SOURCE_DIR}/model`) selects the files. The file names inside it stay fixed.

The param keeps blob names (`in0`, `out0`), so `ex.input("in0")` and `ex.extract("out0")` do not change.

Alternatives rejected:

- `ncnn2mem`: needs the NCNN tools at build time and replaces blob names with numeric ids, so the extractor code would change.
- `.incbin` in assembly: not supported by MSVC.
- `xxd -i`: an extra tool, not always installed on Linux or Windows.
- C23 `#embed`: the project uses C++14.

Cost: the generated source is about 14 MB of text for 2.35 MB of weights. It compiles in seconds and only when a model file changes.

### 8. NCNN must be static

After the NCNN lookup, `CMakeLists.txt` checks the result:

- for an imported or built target: `get_target_property(... TYPE)` must be `STATIC_LIBRARY`; an `INTERFACE` target from `find_package` is followed to its linked `ncnn` library;
- for the plain `find_library` path: the library file must end in `CMAKE_STATIC_LIBRARY_SUFFIX` (`.a` or `.lib`).

Otherwise configuration fails with `FATAL_ERROR` naming NCNN and static linking. `find_library` is told to prefer the static name, so a directory with both `libncnn.a` and `libncnn.dylib` picks the static one.

`scripts/build_ncnn.sh` already builds a static NCNN, so nothing else changes.

## Risks / Trade-offs

- [Silence recall falls on loud and medium files: 65 % → 62 % on loud files, 85 % → 69 % overall] → Accepted: F1 rises from 0.872 to 0.960. `--no-gain` gives the old behavior. The post-processing threshold is not changed here.
- [Acceptance test on `sample/prepared.wav` may fail a gate with the gain on (sample RMS 0.0053, median gain about +20 dB)] → Run it early (task 1.2). If a gate fails, stop and report to the user. Do not change the gates and do not change the defaults on your own. Result of task 1.2: all gates pass against `sample/manifest.json` except the raw endpoint error (3.19 s), because the manifest splits continuous speech at 1:14.57 and 1:41.71. Decision (user, 2026-12-19): raw endpoints are compared with `tests/data/prepared_segments.json` (raw segments of the program with the default gain, checked by listening); planned segments are still compared with the manifest; the gates are unchanged. The test switches in task 4.2.
- [The raw endpoint reference `tests/data/prepared_segments.json` is the output of the gain itself, so it checks stability, not independent accuracy] → Accepted: the segments were checked by listening, and the planned segments are still checked against the manifest. If the defaults or the model change, the reference must be made again and checked by listening.
- [Programs or scripts that pass an unknown 6th argument now fail] → The only known caller is `firered_vad_ncnn/run.py`. The README documents the change.
- [Every caller of the old five-argument form breaks] → Known callers: `firered_vad_ncnn/run.py`, `scripts/test_sanitize.sh`, `tests/test_firered_vad_cli.py`, README. All change in this change.
- [A model change needs a rebuild] → Accepted: the model is versioned with the code (`model/SOURCE.md`). `FIRERED_MODEL_DIR` covers custom models.
- [The binary grows by about 2.4 MB] → Accepted.
- [Low-level steady noise in long pauses can be boosted up to +30 dB and look like speech] → It is bounded by `max_gain` and the fast attack, and the experiment measured it (false speech 0.08 h → 0.15 h). No extra mitigation in this change.
- [The gain is not fully scale-invariant on a quiet file: on `sample/prepared.wav` against a −6 dB copy, the largest difference is 0.63 and the mean 0.017 (MTG: 0.049 and 0.00046), because frames move across the silence threshold and the model reacts to small level changes] → Decision (user, 2026-12-19): the test checks only that the mean difference with `--no-gain` is at least 5 times the mean with the gain (measured 8.3×). No absolute limits.
- [Defaults in dB differ slightly from the experiment: target −23 dBFS = 0.0707946 (experiment 0.07), cap 30 dB = ×31.6227766 (experiment ×31.6)] → Gains are up to 0.1 dB higher. The silence threshold is −70 dBFS (experiment −80 dBFS); the experiment variant with 0.0003 (−70.5 dBFS) gave the same totals as −80 (missed 0.198 h, false 0.154 h, silence recall 68.5 %, F1 0.960). The comparison with the experiment program runs it with the exact values `0.070794578438413802`, `0.00031622776601683794` and `31.622776601683793` (17 significant digits). Rounded values such as `0.0707946` change probabilities by up to 2.4e-3, because frames near the silence threshold change sides; task 5.2 confirms that the metrics hold.

## Migration Plan

- Rebuild with `scripts/setup.sh`. The output of existing calls changes, and callers get the new behavior by default.
- Callers remove the four model arguments, and Python callers remove `model_dir` / `--model-dir`.
- Rollback for a user: add `--no-gain` (program) or `gain=False` / `--no-gain` (Python tool).
- After implementation, mark `docs/plans/firered-vad-gain-normalization.md` as superseded by this change. Do not delete it: the change and the report refer to it.
