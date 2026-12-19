# adaptive-feature-gain Specification

## Purpose

Raises the level of quiet VAD input toward a target level inside the inference program, so that FireRedVAD detects quiet speech without any change to the input audio. Covers the gain algorithm, its default settings and the quality it must keep. How the gain is turned on, off or tuned from the command line is in the `firered-vad-program` spec.

## Requirements

### Requirement: Gain is on by default
`build/firered_vad` SHALL apply the adaptive gain when no gain option is given. `--no-gain` SHALL turn the gain off and skip all gain code.

#### Scenario: Default run applies the gain
- **WHEN** the program runs on a recording whose speech is about 20 dB below the target level, with no gain option
- **THEN** the mean speech probability is higher than with `--no-gain`

### Requirement: Gain is applied to features, one value per frame
The gain SHALL be applied to the log-mel features of each 10 ms fbank frame before CMVN, by adding `2·ln(gain)` to all 80 bins. The input WAV SHALL NOT be changed, and no audio file SHALL be written.

#### Scenario: Feature gain matches audio gain
- **WHEN** `sample/prepared.wav` and a copy of it attenuated by 6 dB are both processed with the gain on
- **THEN** the mean absolute difference between their speech probabilities with `--no-gain` is at least 5 times the mean absolute difference with the gain

### Requirement: Frame level
The level of a frame SHALL be the RMS of its 400 samples after removing the frame mean, on the float scale (int16 value / 32768).

#### Scenario: DC offset does not change the level
- **WHEN** a constant offset is added to all samples of a frame
- **THEN** the frame level is unchanged

### Requirement: Silent frames
A frame whose level is below the silence threshold (`10^(silence_threshold/20)`, with `silence_threshold` in dBFS) SHALL get gain 1 and SHALL NOT change the gain state.

#### Scenario: Digital silence is not boosted
- **WHEN** the input is all zeros
- **THEN** every frame gets gain 1 and the output equals the output with `--no-gain`

#### Scenario: Silence inside speech keeps the gain state
- **WHEN** a silent passage lies between two passages of the same level
- **THEN** the first frame after the silence has the same gain as the last frame before it

### Requirement: Boost only, with a cap
For a non-silent frame, the target gain SHALL be `10^(target/20) / level`, with `target` in dBFS, limited to the range `[1, 10^(max_gain/20)]`, with `max_gain` in dB. The gain SHALL never be below 1.

#### Scenario: Loud input is not attenuated
- **WHEN** every frame is louder than `target`
- **THEN** every frame gets gain 1 and the output equals the output with `--no-gain`

#### Scenario: Quiet noise is not boosted above the cap
- **WHEN** a non-silent frame is 40 dB below `target` and `max_gain` is 30
- **THEN** the gain of that frame is +30 dB

### Requirement: Gain smoothing
The gain SHALL be smoothed in the log domain: `L = α·L + (1−α)·ln(target_gain)`, with `α = exp(−10 ms / attack_ms)` when the target is below `L` and `α = exp(−10 ms / release_ms)` otherwise.

#### Scenario: Loud sound after a quiet passage
- **WHEN** the level rises by 20 dB in one step after a long quiet passage
- **THEN** the remaining gain error in dB falls to 1/e of its initial value after `attack_ms` (±1 frame)

#### Scenario: Quiet passage after a loud sound
- **WHEN** the level falls by 20 dB in one step after a long loud passage
- **THEN** the remaining gain error in dB falls to 1/e of its initial value after `release_ms` (±1 frame)

### Requirement: Initial gain
Before the first frame, the gain state SHALL be set from the RMS of the non-silent frames that start within `release_ms` of the first non-silent frame, with the same limits as the target gain. With no non-silent frame, the gain SHALL stay 1.

#### Scenario: Quiet recording is boosted from the start
- **WHEN** a recording has a constant level 20 dB below `target` from the first sample
- **THEN** the first non-silent frame already has the target gain (+20 dB)

### Requirement: Default settings
The gain SHALL use these defaults: `target` −23 dBFS, `silence_threshold` −70 dBFS, `attack_ms` 100, `release_ms` 500, `max_gain` 30 dB.

#### Scenario: Defaults equal explicit settings
- **WHEN** the program runs once with no gain option and once with `--target=-23 --silence-threshold=-70 --attack-ms=100 --release-ms=500 --max-gain=30`
- **THEN** the two outputs are byte-identical

### Requirement: Acceptance gates still pass
With the gain on by default, the acceptance test on `sample/prepared.wav` SHALL pass the existing gates in `tests/vad_eval.py` without changing them. Planned segments SHALL be compared with `sample/manifest.json`. Raw endpoints SHALL be compared with `tests/data/prepared_segments.json`, because the manifest splits continuous speech at 1:14.57 and 1:41.71. That file holds the raw segments of the program with the default gain, checked by listening.

#### Scenario: Sample acceptance with the gain
- **WHEN** `tests/test_acceptance.py` runs with the default options
- **THEN** precision, recall, F1, silence recall and segment coverage against `sample/manifest.json` meet the existing gates
- **AND** the raw endpoint error against `tests/data/prepared_segments.json` meets the existing 1.5 s gate
