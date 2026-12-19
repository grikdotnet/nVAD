# Proposal

## Why

FireRedVAD misses much of the speech in quiet recordings. The fixed CMVN does not remove the level of the input, so quiet speech looks like low-energy non-speech to the model. On the fixtures in `/opt/workspaces/fixtures` (4.4 h of speech), the current program misses 0.94 h of speech, and almost all of it is in the quiet recordings.

The experiment in `experiments/agc/` (report: `experiments/agc/out/report.md`, 2026-12-14..16) tested an adaptive gain applied to the log-mel features. A boost-only gain with attack 100 ms and release 500 ms gave the best overall balance:

| Variant | Missed speech | False speech | Silence recall | F1 |
|---|---|---|---|---|
| No gain (current) | 0.94 h | 0.08 h | 85 % | 0.872 |
| Adaptive gain, boost only, 100/500 | 0.20 h | 0.15 h | 69 % | 0.960 |

On the loud recordings, 100/500 costs little: silence recall falls from 65 % to 62 %, and F1 is 0.981. The experiment code is a separate program; the main program `build/firered_vad` does not have the gain yet.

## What Changes

- `build/firered_vad` applies an adaptive, boost-only gain to the log-mel features of each 10 ms frame, before CMVN. The gain is computed from the frame level (RMS) and smoothed: fast when the gain goes down (attack 100 ms), slower when the gain goes up (release 500 ms). The input WAV is not changed and no audio file is written.
- **BREAKING (output values)**: the gain is **on by default**. Speech probabilities printed by `build/firered_vad` change for any input with non-silent frames quieter than the target level (−23 dBFS). `--no-gain` restores the current output byte for byte.
- New program options to tune the gain: `--target` (dBFS, default −23), `--silence-threshold` (dBFS, default −70), `--attack-ms` (default 100), `--release-ms` (default 500), `--max-gain` (dB, default 30). Each is optional and takes its value as `--max-gain=30` or `--max-gain 30`.
- All levels are in dB, so the defaults are round numbers. They differ slightly from the experiment: target −23 dBFS = 0.0708 (experiment 0.07, −23.1 dBFS), cap 30 dB = ×31.62 (experiment ×31.6). Gains are up to 0.1 dB higher than in the experiment. The silence threshold is −70 dBFS instead of the experiment's −80 dBFS; the experiment run at −70.5 dBFS gave the same totals.
- **BREAKING (command line)**: the program becomes one self-contained binary. NCNN is linked statically, and the model (`model/firered_vad_non_stream.ncnn.param`, `.ncnn.bin`) and the CMVN statistics (`model/cmvn_means.bin`, `cmvn_istd.bin`) are embedded at build time. The four model arguments are removed: usage becomes `firered_vad <wav_file> [options]`. The program reads no file except the WAV. A model change needs a rebuild. The binary grows from 4.4 MB to about 6.8 MB.
- **BREAKING (command line)**: options after the WAV path may come in any order. An unknown option, a missing value, a duplicate option or an out-of-range value prints the usage text and exits with a non-zero status. Today, an unknown 6th argument is silently ignored.
- **BREAKING (Python API)**: `firered_vad_ncnn.run` drops `--model-dir`, the `model_dir` parameter of `detect_speech` and `run_ncnn`, and `DEFAULT_MODEL_DIR`.
- `firered_vad_ncnn.run` (command line and `detect_speech`) gets a `gain` switch, on by default; `--no-gain` / `gain=False` passes `--no-gain` to the program. The JSON output records whether the gain was on.
- `docs/plans/firered-vad-gain-normalization.md` is replaced by this change; README documents the gain.

## Capabilities

### New Capabilities

- `adaptive-feature-gain`: level normalization of the VAD input inside the inference program — the gain algorithm, its default settings and the quality it must keep.
- `firered-vad-program`: the program as a whole — one binary with NCNN, the model and the CMVN statistics inside; the command line (WAV path, options, short help, error messages); and how the Python tool calls it, including the gain switch.

### Modified Capabilities

None. The project has no specs under `openspec/specs/` yet.

## Impact

- Code: `src/firered_vad.cpp` (loading the embedded model, option parsing, gain call before `apply_cmvn`); new `src/feature_gain.h` (gain algorithm, header only like `src/cmvn.h`); `firered_vad_ncnn/run.py`.
- Build: `CMakeLists.txt` generates a source file with the model data (new script `cmake/embed_files.cmake`), rejects a shared NCNN library, and adds the new C++ unit test file to `firered_vad_unit_tests`. No new tools or dependencies.
- Scripts: `scripts/test_sanitize.sh` calls the program without model paths. Nothing under `experiments/` is changed: the experiment program `experiments/agc/bin/firered_vad_agc` still takes model paths, and `experiments/agc/evaluate.py` is only run.
- Tests: new C++ unit tests (`tests/cpp/test_feature_gain.cpp`); new program tests in `tests/test_firered_vad_cli.py` (the four missing-model tests are replaced by a run from an empty directory); new Python tool tests in `tests/test_run.py`. The acceptance test (`tests/test_acceptance.py`) now runs with the gain on and must still pass its gates; its raw endpoints are compared with the new reference `tests/data/prepared_segments.json` instead of `sample/manifest.json`, which splits continuous speech.
- Users: results change for quiet input. Anyone who needs the old output adds `--no-gain`. Callers drop the four model arguments; a custom model needs a rebuild with `-DFIRERED_MODEL_DIR=<dir>`.
- Out of scope: model, NCNN conversion, CMVN statistics, post-processing defaults (threshold 0.4 and others), streaming VAD, multi-channel `WAVE_FORMAT_EXTENSIBLE` input.
