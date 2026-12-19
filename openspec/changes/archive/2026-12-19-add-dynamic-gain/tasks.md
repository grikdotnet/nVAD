# Tasks

## How to work

**TDD.** In each task, write the tests first, then the code (design decision 5). A task is accepted when its tests pass on the new code and the whole suite passes. The failure of a new test before the code exists is not checked.

**CHECK** — a check of existing code or a one-time comparison. It is a task of its own or an item in a task's acceptance. If it fails, stop and report the numbers to the user. Do not change limits or defaults on your own.

**Commands** used in the acceptance criteria (run from the repo root; the build directory is configured by `scripts/setup.sh`):

| Name | Command | "Passes" means |
|---|---|---|
| `CXX <filter>` | `cmake --build build && build/firered_vad_unit_tests <filter>` | exit 0; every line `[  OK  ]` |
| `CTEST` | `cmake --build build && ctest --test-dir build --output-on-failure` | exit 0 |
| `PY <k>` | `python3 -m unittest discover -s tests -v -k <k>` | exit 0; no `skipped` for the named tests |
| `PYALL` | `python3 -m unittest discover -s tests` | exit 0 |
| `RUN <wav> [opts]` | `build/firered_vad <wav> --probabilities-only [opts]` (from task 2.2 on) | — |
| `CMP_BASELINE [opts]` | `cmp` of `RUN <file> [opts]` with `$TMPDIR/baseline/<file>.txt` for `SAMPLE`, `QUIET` and `LOUD`, and of the stdout of `python3 -m firered_vad_ncnn.run sample/prepared.wav [opts]` with `$TMPDIR/baseline/segments.txt` | all four `cmp` exit 0 |
| `MODEL_ARGS` | `model/firered_vad_non_stream.ncnn.param model/firered_vad_non_stream.ncnn.bin model/cmvn_means.bin model/cmvn_istd.bin` (old program and experiment program only) | — |

**Shared test helpers** (written once, in the first task that needs them, and reused):

- C++, `tests/cpp/test_feature_gain.cpp`: `Sine(level_dbfs, frames)`, `Steps({{level_dbfs, frames}, …})`, `Zeros(frames)` — sample vectors for tasks 1.3 and 3.1–3.6.
- Python, `tests/test_firered_vad_cli.py`: `tone_wav(level_dbfs, seconds)` and `segments_wav([(level_dbfs or None, seconds), …])` (None = zeros) — WAV files for `GainOptionsTest` and `GainProgramTest`.

Files used in checks: `QUIET` = `/opt/workspaces/fixtures/audio/S06.wav`, `LOUD` = `/opt/workspaces/fixtures/audio/MTG_32006.wav`, `SAMPLE` = `sample/prepared.wav`.

## 1. Baseline (no product code changes)

- [x] 1.1 CHECK Existing suite and baseline outputs on HEAD.
  - Run the suite on HEAD.
  - Build HEAD into `$TMPDIR/firered_vad_baseline` and save its `--probabilities-only` output (with `MODEL_ARGS`) for `SAMPLE`, `QUIET` and `LOUD` as `$TMPDIR/baseline/{sample,quiet,loud}.txt`.
  - Save the stdout of `python3 -m firered_vad_ncnn.run sample/prepared.wav` (HEAD code) as `$TMPDIR/baseline/segments.txt`.

  Accept: `CTEST` and `PYALL` exit 0; `PY Acceptance` shows `test_segments_match_manifest ... ok`; each probability file has exactly `1 + (samples − 400) // 160` lines for its WAV; `segments.txt` is not empty.
- [x] 1.2 CHECK Acceptance risk. Run `experiments/agc/bin/firered_vad_agc` with `--agc 0.0707946 0.000316228 100 500 31.6227766 --boost-only` on `SAMPLE` and feed the probabilities through the steps of `tests/test_acceptance.py`.
  - Note: planned segments against `sample/manifest.json`: precision 0.9973, recall 0.9879, F1 0.9926, silence_recall 0.9144, min_segment_coverage 0.9634 (all pass). Raw endpoint error against the manifest was 3.19 s, because the manifest splits continuous speech at 1:41.71. Decision (user, 2026-12-19): raw endpoints are compared with `tests/data/prepared_segments.json`, made from this run and checked by listening (30 segments; endpoint error 0). The test switches to it in task 4.2.
- [x] 1.3 CHECK Fbank equivalence (tests existing code; it is the premise of the design). Create `tests/cpp/test_feature_gain.cpp` with the shared C++ helpers and add it to `firered_vad_unit_tests` in `CMakeLists.txt`. For a sine at −30 dBFS plus white noise at −50 dBFS:
  - compare the fbank of `g·x` with the fbank of `x` plus `2·ln(g)`, for g = 0.5 and g = 2;
  - include only bins above the log floor.

  Accept: `CXX feature_gain_fbank` passes with the largest difference ≤ 1e-3; the measured value is written in a comment in the test; `CTEST` passes. If it fails, stop here: the design depends on it.
  - Note: largest difference 9.57e-07 (g = 0.5 and 2, 200 frames).

## 2. Self-contained program (design decisions 7 and 8)

The gain is not touched in this group. New build tests go to `tests/test_self_contained.py`; they are skipped when `cmake` is not on `PATH`.

- [x] 2.1 NCNN must be static (`CMakeLists.txt`). Tests, class `StaticNcnnTest`:
  - **Runtime libraries:** `otool -L build/firered_vad` (macOS) or `ldd build/firered_vad` (Linux) lists no entry containing `ncnn`, and only system C/C++ runtime libraries.
  - **Shared NCNN rejected:** the test makes a fake NCNN prefix in a temporary directory (`include/ncnn/net.h` copied from `runtime/ncnn`, an empty `lib/libncnn.dylib` or `lib/libncnn.so`) and runs `cmake -S . -B <tmp>/build -DNCNN_ROOT=<prefix>`. Configuration exits non-zero, and its output contains `NCNN` and `static`.
  - **Normal configure still works:** `cmake -S . -B <tmp>/build2` with the default NCNN exits 0.

  Accept: `PY StaticNcnn` passes with no skips; `CTEST` passes.
- [x] 2.2 Embedded model, WAV-only command line, and the Python tool without a model directory (design decisions 4 and 7).
  - Program and build: `cmake/embed_files.cmake`, `src/model_data.h`, `src/firered_vad.cpp`, `CMakeLists.txt` with target `firered_model_data` and cache path `FIRERED_MODEL_DIR`.
  - Python tool: remove `model_dir` from `run_ncnn` and `detect_speech`, `DEFAULT_MODEL_DIR` and `--model-dir`.
  - `scripts/test_sanitize.sh` drops the model paths.

  Tests:
  - `tests/test_firered_vad_cli.py`:
    - `run_program(*args)` calls `[EXECUTABLE, *args]` with no model paths; all existing tests use it;
    - `test_rejects_missing_cmvn_means`, `_cmvn_istd`, `_model_param`, `_model_weights` are removed;
    - new `test_runs_from_empty_directory`: copy the binary alone into an empty temporary directory, run it there with the absolute path of a generated WAV; exit 0 and stdout equal to `build/firered_vad` on the same WAV;
    - `test_rejects_missing_wav` now checks: exit 1, stdout empty, stderr exactly `error: <path>: file not found` plus a newline.
  - `tests/test_self_contained.py`, class `ModelEmbedTest`:
    - **Wrong CMVN size:** copy `model/` into a temporary directory, cut `cmvn_means.bin` to 316 bytes, configure with `-DFIRERED_MODEL_DIR=<copy>` and build target `firered_model_data`; the build fails and its output names `cmvn_means.bin` and `316`;
    - **Missing file:** the same with `cmvn_istd.bin` removed; the build fails and names the file.
  - `tests/test_run.py`:
    - all `model_dir=self.dir` arguments and the `--model-dir` option are removed from the existing tests;
    - the fake program writes its argv to a file next to it (used again in 4.3);
    - new `test_program_gets_wav_and_probabilities_only`: the default `detect_speech` call runs the program with exactly `[<wav>, "--probabilities-only"]`;
    - new `test_model_dir_option_is_rejected`: `main([wav, "--model-dir", "model"])` raises `SystemExit` with code 2.

  Accept:
  - `PY FireRedVadProgram`, `PY ModelEmbed` (no skips), `PY test_run`, `CTEST`, `PYALL` and `scripts/test_sanitize.sh` pass;
  - `grep -rn "model_dir\|model-dir\|DEFAULT_MODEL_DIR" firered_vad_ncnn tests` prints only lines from `firered_vad_ncnn/convert_to_ncnn.py` (the separate model conversion tool, which keeps its own `--model-dir`) and from `test_model_dir_option_is_rejected` in `tests/test_run.py`;
  - CHECK `CMP_BASELINE` passes (the embedded program gives the old output);
  - CHECK after `touch model/cmvn_istd.bin`, `cmake --build build --verbose` shows `embed_files.cmake` running and `firered_vad` being linked again; a second `cmake --build build` right after does nothing for `firered_vad`.

## 3. Gain algorithm (`src/feature_gain.h`)

Tests go to `tests/cpp/test_feature_gain.cpp` (created in 1.3) and use its shared helpers.

- [x] 3.1 Frame level (`FrameRms`). Tests:
  - a sine of amplitude A gives level `A/√2` (±1e-6);
  - a sine plus a constant offset gives the same level (±1e-9);
  - zeros give 0;
  - the result has `num_frames` values.

  Accept: `CXX feature_gain_rms` and `CTEST` pass.
- [x] 3.2 Settings and validation (`FeatureGainSettings`, `ValidateFeatureGainSettings`). Tests:
  - the default struct equals {−23, −70, 100, 500, 30};
  - validation rejects `target` 0.1 dBFS (above full scale);
  - it rejects `silence_threshold` ≥ `target`;
  - it rejects `attack_ms` 0, `release_ms` 0 and `max_gain` −0.1;
  - it rejects NaN and ±inf in each field;
  - it accepts the bounds: `target` 0, `max_gain` 0, `silence_threshold` just below `target`.

  Accept: `CXX feature_gain_settings` and `CTEST` pass.
- [x] 3.3 Target gain, cap, boost-only floor and silent frames (`FrameLogGains`, no smoothing yet). Tests:
  - constant level above `target` → every log gain is 0;
  - constant level 40 dB below `target` → every log gain is `30·ln(10)/20` (±1e-9);
  - zeros → every log gain is 0;
  - quiet passage, then silence, then the same quiet passage → the gain of the first frame after the silence equals the gain of the last frame before it (±1e-12), and silent frames have log gain 0.

  Accept: `CXX feature_gain_target` and `CTEST` pass.
- [x] 3.4 Smoothing with attack and release, in the log domain. Tests, with a long steady passage before each step:
  - a +20 dB step: the gain error in dB falls to 1/e after `attack_ms/10` frames (±1 frame);
  - a −20 dB step: the gain error falls to 1/e after `release_ms/10` frames (±1 frame).

  Accept: `CXX feature_gain_smoothing` and `CTEST` pass.
- [x] 3.5 Warm-up initial gain. Tests:
  - constant level 20 dB below target from sample 0 → the log gain of frame 0 is `ln(10)` (±1e-6);
  - 1 s of zeros, then the same level → the first non-silent frame has `ln(10)` (±1e-6);
  - 600 ms at −20 dB re target, then loud → frame 0 has `ln(10)` (±1e-6), because the warm-up uses only frames within `release_ms` (500 ms);
  - 300 ms at −20 dB re target, then loud → the log gain of frame 0 is below `ln(10)`, because loud frames inside the warm-up window lower it.

  Accept: `CXX feature_gain_initial` and `CTEST` pass.

- [x] 3.6 Applying the gain to features (`ApplyFeatureGain`). Tests:
  - every bin of frame t increases by exactly `(float)(2·L_t)`;
  - frames with `L_t = 0` are bit-identical to the input;
  - the feature vector size is unchanged.

  Accept: `CXX feature_gain_apply` and `CTEST` pass.

## 4. Gain in the program

- [x] 4.1 Option parsing and validation in `src/firered_vad.cpp` (design decision 3). The parsed settings are stored; 4.2 uses them. Range checks are covered by the C++ tests of 3.2; this task tests parsing and wiring only. Tests: class `GainOptionsTest` in `tests/test_firered_vad_cli.py`, each on a 1 s `tone_wav`:
  - **Option order:** `--release-ms=2000 --probabilities-only` prints only `<frame>\t<probability>` lines.
  - **Value forms:** `--max-gain=20` and `--max-gain 20` give byte-identical stdout.
  - **Rejected options**, one table-driven test with a `subTest` per row; each row expects exit 1, `Usage:` in stdout and the bad argument named in stderr:
    - unknown `--probabilities`, and `extra.wav` after the WAV path (stderr is exactly `error: <argument>: unknown option` plus a newline);
    - a repeated `--attack-ms=100`;
    - `--max-gain` with no value;
    - `--max-gain=abc`, `--max-gain=nan`;
    - `--max-gain=-1` (one out-of-range value, to show the validation is called);
    - `--no-gain --max-gain=20`.
  - **Short help:**
    - **No WAV path**, one test with a `subTest` for `[]` and `["--no-gain"]`: exit 1, stdout starts with `Usage:`. It replaces `test_usage_without_arguments`;
    - with `--help` and with `-h`: exit 0 and the same stdout as with no arguments;
    - the help names `wav_file` and the seven options, does not name `model.param` or `cmvn_means.bin`, shows the defaults −23, −70, 100, 500, 30, and has at most 25 lines;
    - the example call from the help, run from the repo root, exits 0 and prints one line per frame (skipped when `SAMPLE` is missing).
  - **Order of checks:** with a missing WAV path and `--max-gain=-1`, stdout contains `Usage:`, stderr names `--max-gain` and does not contain `file not found`.

  Accept: `PY GainOptions` and `PYALL` pass; `grep -n test_usage_without_arguments tests/test_firered_vad_cli.py` prints nothing.
- [x] 4.2 Call `ApplyFeatureGain` after fbank and before `apply_cmvn`, unless `--no-gain` is given. Tests: class `GainProgramTest` in `tests/test_firered_vad_cli.py`:
  - **Gain applied** (skipped when `SAMPLE` is missing): a 20 s slice of `SAMPLE` attenuated by 20 dB, written by the test into a temporary directory, has a higher mean probability by default than with `--no-gain`. Synthetic tones are not used: the model does not treat them as speech.
  - **Scale invariance** (skipped when `SAMPLE` is missing): `SAMPLE` and a copy at −6 dB, written by the test into a temporary directory:
    - the mean absolute difference with `--no-gain` is ≥ 5 × the mean absolute difference with the gain (no absolute limits; decision of the user, 2026-12-19). The test message prints both means and the largest differences.
  - **Unchanged cases:**
    - `segments_wav([(None, 1), (-10, 1)])` (zeros, then −10 dBFS) gives stdout byte-identical to `--no-gain`; the math of both parts is covered in C++ (3.3, 3.6), so this checks the wiring;
    - no options give stdout byte-identical to `--target=-23 --silence-threshold=-70 --attack-ms=100 --release-ms=500 --max-gain=30`.

  - **Acceptance reference:** `tests/test_acceptance.py` compares raw endpoints with `tests/data/prepared_segments.json` (already created: 30 raw segments of the experiment program with the default gain, checked by listening) instead of `sample/manifest.json`; planned segments are still compared with the manifest; the docstring and `docs/testing.md` say so.

  Accept:
  - `PY GainProgram` passes with no skips, and `PYALL` passes. If scale invariance fails the 5× ratio, stop and report the measured values;
  - `PY Acceptance` shows `test_segments_match_manifest ... ok`; raw segments of `RUN SAMPLE` equal `tests/data/prepared_segments.json` (max endpoint error 0);
  - CHECK `CMP_BASELINE --no-gain` passes for the three program files (the Python file is compared in 4.3, after the tool gets `--no-gain`);
  - CHECK for `SAMPLE` and every WAV in `/opt/workspaces/fixtures/audio` that the experiment program can read (it rejects the WAVE_FORMAT_EXTENSIBLE files `R8001_M8004.wav` and `R8003_M8001.wav`; list the skipped files in the note), `RUN <file>` and `experiments/agc/bin/firered_vad_agc MODEL_ARGS <file> --agc 0.070794578438413802 0.00031622776601683794 100 500 31.622776601683793 --boost-only` differ by at most 1e-6 in every probability; the number of files and the largest difference are written in the task note.
  - Note: experiment comparison with exact values (--agc 0.070794578438413802 0.00031622776601683794 100 500 31.622776601683793 --boost-only): 18 files compared (SAMPLE plus 17 of the 19 fixture WAVs), largest difference 0.0. Skipped R8001_M8004.wav and R8003_M8001.wav: the experiment program rejects WAVE_FORMAT_EXTENSIBLE. Scale invariance: mean with gain 0.01740 (max 0.6323), mean --no-gain 0.14424 (max 0.6881), ratio 8.3. CMP_BASELINE --no-gain identical for the three program files. Acceptance: raw endpoint error 0.000 s.

- [x] 4.3 Python gain switch in `firered_vad_ncnn/run.py` (design decision 4: `run_ncnn(..., gain=True)`, `detect_speech(..., gain=True)`, `--gain/--no-gain`, `"gain"` in the JSON options, docstrings). Tests: class `GainSwitchTest` in `tests/test_run.py`, using the argv file of the fake program (task 2.2):
  - `gain=False` passes `--no-gain` (the default call is covered by `test_program_gets_wav_and_probabilities_only` from 2.2);
  - **JSON switch**, one test with a `subTest` for `[]` → `"gain": true` and `["--no-gain"]` → `"gain": false` in `options`, run as `main(["x.wav", *extra, "--json"])`.

  Accept: `PY GainSwitch` and `PYALL` pass; CHECK `CMP_BASELINE --no-gain` passes (all four files).
  - Note: CMP_BASELINE --no-gain passes for all four files.

## 5. Finish

- [x] 5.1 README and its test.
  - Program usage: `build/firered_vad <wav_file> [options]`; the help in a block that starts with `Usage: firered_vad`; the seven options with units and defaults; the gain is on by default; `--no-gain`; options in any order; unknown options are rejected; the parameter table without the four model rows; examples without model paths; the model is embedded, and `-DFIRERED_MODEL_DIR=<dir>` rebuilds with another model.
  - Python tool and library: no `--model-dir` row and no `model_dir` text; `--no-gain` and `gain=False`.
  - Test: new `tests/test_readme.py`, class `ReadmeTest` (skipped when `SAMPLE` is missing):
    - takes every line in README `bash` code blocks that starts with `build/firered_vad` or `python3 -m firered_vad_ncnn.run` (joining `\` continuations) and runs it from the repo root; each exits 0;
    - the `Usage: firered_vad` block equals the stdout of `build/firered_vad --help` line for line.

  Accept: `PY Readme` (no skips) and `PYALL` pass; `grep -n "cmvn_means.bin\|ncnn.param\|model-dir\|model_dir" README.md` finds only the "Model files" section (how the model was made).
- [x] 5.2 CHECK Final suites and experiment results.
  - `scripts/test_sanitize.sh` exits 0 on the final code.
  - `PY Acceptance` shows `test_segments_match_manifest ... ok` with the gain on, and `git diff --quiet tests/vad_eval.py` exits 0 (gates unchanged).
  - Experiment totals with the defaults. Do not edit anything under `experiments/`. Write a driver script `$TMPDIR/eval_defaults.py` that imports `experiments/agc/evaluate.py` as a module, replaces its `VARIANTS` with two entries (`boost_100_500` with its original arguments, and `defaults` = `--agc 0.070794578438413802 0.00031622776601683794 100 500 31.622776601683793 --boost-only`), and calls its `main()` with `--inputs $TMPDIR/agc_inputs --out $TMPDIR/agc_eval`. `$TMPDIR/agc_inputs` holds mono 16-bit PCM copies of the two WAVE_FORMAT_EXTENSIBLE fixtures (`afconvert -f WAVE -d LEI16@16000 -c 1 --mix`), which Python `wave` cannot read; the other files are read from the fixtures directory. Task 4.2 showed that `defaults` gives the same probabilities as the program, so its totals are the program's totals. Accept: the `boost_100_500` row reproduces the report (0.20 h missed, 0.15 h false speech, 69 % silence recall, F1 0.960); the `defaults` totals are within ±0.01 h missed and false speech, ±1 % silence recall and ±0.002 F1 of that row; both rows are written in the task note; `git status --short experiments` shows no change.
  - Note (reviewer, 2026-12-19): `scripts/test_sanitize.sh` exit 0 (22 Python tests OK, 0 leaks); `PYALL` 62 tests OK; `test_segments_match_manifest` ok; `tests/vad_eval.py` unchanged. Experiment totals (18 files): `boost_100_500` precision 0.9648, recall 0.9550, F1 0.9599, silence recall 68.60 %, missed 0.198 h, false 0.154 h; `defaults` 0.9648, 0.9551, 0.9599, 68.59 %, 0.198 h, 0.154 h. Within tolerance.
- [x] 5.3 Mark `docs/plans/firered-vad-gain-normalization.md` as superseded. Accept: the status line (line 3) contains `Superseded by openspec/changes/add-dynamic-gain`, and the defaults table shows `release_ms` 500, `silence_threshold` −70 dBFS and `max_gain` 30 dB.

## Workflow follow-up

- Archive the change after review, so `adaptive-feature-gain` and `firered-vad-program` become main specs in `openspec/specs/`.
